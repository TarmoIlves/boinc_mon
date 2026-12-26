"""Reusable zero-dependency OpenSSH local port-forwarding tunnel manager.

Supports encrypted RPC over the public internet via:
  1. Direct SSH tunnel:  ssh -N -L 127.0.0.1:<local>:127.0.0.1:<rpc_port> user@host
  2. ProxyJump (-J):     ssh -N -J userA@bastion -L 127.0.0.1:<local>:127.0.0.1:<rpc_port> userB@lan_host
  3. Bastion-to-LAN:     ssh -N -L 127.0.0.1:<local>:<lan_host>:<rpc_port> userA@bastion
     (used when ssh_jump is set and ssh_enabled is False, e.g. a Windows LAN host without SSH)
"""

import atexit
import getpass
import os
import socket
import subprocess
import sys
import threading
import time

from core import ssh_telemetry

_LOCK = threading.Lock()
_KEY_LOCKS = {}
_HOST_REGISTRY = {}
_TUNNELS = {}


def _get_key_lock(key):
    with _LOCK:
        lk = _KEY_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _KEY_LOCKS[key] = lk
        return lk


def parse_jump_spec(jump_spec):
    """Parse '[user@]host[:port]' into (user_or_none, host, port_or_none)."""
    raw = (jump_spec or "").strip()
    if not raw:
        return None, "", None
    user = None
    rest = raw
    if "@" in rest:
        user, rest = rest.rsplit("@", 1)
        user = user.strip() or None
    host = rest.strip()
    port = None
    if host.startswith("["):
        end_br = host.find("]")
        if end_br != -1:
            after = host[end_br + 1:].strip()
            host = host[1:end_br].strip()
            if after.startswith(":") and after[1:].isdigit():
                port = int(after[1:])
    elif host.count(":") == 1:
        h_part, p_part = host.rsplit(":", 1)
        if h_part and p_part.isdigit():
            host = h_part.strip()
            port = int(p_part)
    return user, host, port


def _norm_host_key(raw_host):
    return (raw_host or "").strip().lower()


def register_hosts(hosts):
    """Register configured hosts so _rpc_call can transparently route ssh_tunnel hosts."""
    new_map = {}
    for h in (hosts or []):
        if not isinstance(h, dict):
            continue
        raw = (h.get("host") or "").strip()
        if not raw:
            continue
        entry = {
            "host": raw,
            "ssh_user": (h.get("ssh_user") or "").strip() or None,
            "ssh_port": int(h.get("ssh_port") or 22),
            "ssh_enabled": bool(h.get("ssh_enabled", True)),
            "ssh_tunnel": bool(h.get("ssh_tunnel", False)),
            "ssh_jump": (h.get("ssh_jump") or "").strip() or None,
        }
        new_map[_norm_host_key(raw)] = entry
        stripped = ssh_telemetry.strip_host_port(raw).lower()
        if stripped and stripped not in new_map:
            new_map[stripped] = entry
    with _LOCK:
        _HOST_REGISTRY.clear()
        _HOST_REGISTRY.update(new_map)


def get_host_tunnel_config(raw_host, host_cfg=None):
    """Return tunnel metadata dict if ssh_tunnel is enabled for this host, else None."""
    if isinstance(host_cfg, dict) and host_cfg.get("ssh_tunnel"):
        raw = (host_cfg.get("host") or raw_host or "").strip()
        if raw and not ssh_telemetry.is_local_host(raw):
            return {
                "host": raw,
                "ssh_user": (host_cfg.get("ssh_user") or "").strip() or None,
                "ssh_port": int(host_cfg.get("ssh_port") or 22),
                "ssh_enabled": bool(host_cfg.get("ssh_enabled", True)),
                "ssh_tunnel": True,
                "ssh_jump": (host_cfg.get("ssh_jump") or "").strip() or None,
            }
    key = _norm_host_key(raw_host)
    if not key:
        return None
    with _LOCK:
        cfg = _HOST_REGISTRY.get(key) or _HOST_REGISTRY.get(ssh_telemetry.strip_host_port(raw_host).lower())
    if cfg and cfg.get("ssh_tunnel") and not ssh_telemetry.is_local_host(cfg.get("host")):
        return dict(cfg)
    return None


def _pick_free_local_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build_tunnel_command(
    remote_host,
    remote_rpc_port,
    local_port,
    ssh_user=None,
    ssh_port=22,
    ssh_jump=None,
    bastion_forward_only=False,
    timeout=6.0,
    platform_name=None,
):
    """Build hardened OpenSSH local port-forwarding command for direct, ProxyJump, or bastion-to-LAN."""
    clean_host = ssh_telemetry.validate_ssh_host(remote_host, label="SSH tunnel host")
    rpc_port = ssh_telemetry.validate_ssh_port(remote_rpc_port, label="BOINC RPC port")
    loc_port = ssh_telemetry.validate_ssh_port(local_port, label="local tunnel port")
    jump = ssh_telemetry.validate_ssh_jump(ssh_jump)
    user = ssh_telemetry.validate_ssh_user((ssh_user or "").strip() or getpass.getuser(), label="SSH user")
    s_port = ssh_telemetry.validate_ssh_port(ssh_port or 22, label="SSH port")

    cmd = [
        "ssh",
        "-N",
        "-o", "ExitOnForwardFailure=yes",
        "-o", "ServerAliveInterval=15",
        "-o", "ServerAliveCountMax=3",
        "-o", f"ConnectTimeout={max(3, int(timeout))}",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "NumberOfPasswordPrompts=1",
    ]

    if jump and bastion_forward_only:
        j_user, j_host, j_port = parse_jump_spec(jump)
        eff_user = ssh_telemetry.validate_ssh_user(j_user or user, label="SSH bastion user")
        eff_host = ssh_telemetry.validate_ssh_host(j_host, label="SSH bastion host")
        eff_port = ssh_telemetry.validate_ssh_port(j_port or s_port, label="SSH bastion port")
        host_for_fwd = f"[{clean_host}]" if ":" in clean_host else clean_host
        forward_spec = f"127.0.0.1:{loc_port}:{host_for_fwd}:{rpc_port}"
        cmd.extend(["-L", forward_spec, "-p", str(eff_port), "--", f"{eff_user}@{eff_host}"])
        return cmd

    if jump:
        cmd.extend(["-J", jump])
    forward_spec = f"127.0.0.1:{loc_port}:127.0.0.1:{rpc_port}"
    cmd.extend(["-L", forward_spec, "-p", str(s_port), "--", f"{user}@{clean_host}"])
    return cmd


def _terminate_proc(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=1.0)
    except Exception:
        pass
    try:
        if proc.stderr is not None:
            proc.stderr.close()
    except Exception:
        pass


def _wait_port_ready(local_port, proc, timeout):
    deadline = time.monotonic() + max(2.0, float(timeout))
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            err = ""
            try:
                err = (proc.stderr.read() or "").strip() if proc.stderr else ""
            except Exception:
                pass
            return False, err or f"SSH tunnel exited ({proc.returncode})"
        try:
            with socket.create_connection(("127.0.0.1", local_port), timeout=0.25):
                return True, ""
        except OSError:
            time.sleep(0.06)
    return False, "SSH tunnel timed out waiting for forwarded port"


def ensure_tunnel(
    remote_host,
    remote_rpc_port,
    ssh_user=None,
    ssh_port=22,
    ssh_jump=None,
    bastion_forward_only=False,
    timeout=6.0,
):
    """Return an active local forwarded port (127.0.0.1:<port>) for the target RPC endpoint."""
    clean_host = ssh_telemetry.validate_ssh_host(remote_host, label="SSH tunnel host")
    rpc_port = ssh_telemetry.validate_ssh_port(remote_rpc_port, label="BOINC RPC port")
    user = ssh_telemetry.validate_ssh_user((ssh_user or "").strip() or getpass.getuser(), label="SSH user")
    s_port = ssh_telemetry.validate_ssh_port(ssh_port or 22, label="SSH port")
    jump = ssh_telemetry.validate_ssh_jump(ssh_jump)
    key = (clean_host.lower(), rpc_port, user, s_port, jump, bool(bastion_forward_only))

    with _LOCK:
        existing = _TUNNELS.get(key)
        if existing is not None:
            proc, local_port = existing
            if proc.poll() is None:
                return local_port

    key_lock = _get_key_lock(key)
    with key_lock:
        with _LOCK:
            existing = _TUNNELS.get(key)
            if existing is not None:
                proc, local_port = existing
                if proc.poll() is None:
                    return local_port
                _TUNNELS.pop(key, None)
                _terminate_proc(proc)

        local_port = _pick_free_local_port()
        cmd = build_tunnel_command(
            clean_host,
            rpc_port,
            local_port,
            ssh_user=user,
            ssh_port=s_port,
            ssh_jump=jump,
            bastion_forward_only=bastion_forward_only,
            timeout=timeout,
        )

        secret_host = clean_host.lower()
        secret_user = user
        secret_port = s_port
        if jump and bastion_forward_only:
            j_user, j_host, j_port = parse_jump_spec(jump)
            secret_host = j_host.lower()
            secret_user = j_user or user
            secret_port = j_port or s_port

        secret = ssh_telemetry._SESSION_SECRETS.get((secret_host, secret_user, secret_port), "")
        env = os.environ.copy()
        env["SSH_ASKPASS"] = ssh_telemetry._ensure_askpass()
        env["SSH_ASKPASS_REQUIRE"] = "force"
        env["BOINC_MON_SSH_SECRET"] = secret
        env.setdefault("DISPLAY", ":0")

        popen_kwargs = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.PIPE,
            "text": True,
            "env": env,
        }
        if sys.platform == "win32":
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        else:
            popen_kwargs["start_new_session"] = True

        proc = subprocess.Popen(cmd, **popen_kwargs)
        ready, err_msg = _wait_port_ready(local_port, proc, timeout=max(float(timeout), 6.0))
        if not ready:
            _terminate_proc(proc)
            if secret and len(secret) >= 3:
                err_msg = err_msg.replace(secret, "***REDACTED***")
            low = err_msg.lower()
            if any(t in low for t in ("permission denied", "passphrase", "password", "authentication failed")):
                ssh_telemetry._SESSION_SECRETS.pop((secret_host, secret_user, secret_port), None)
                raise PermissionError(f"SSH authentication required for tunnel to {clean_host}")
            last_line = err_msg.splitlines()[-1] if err_msg else "SSH tunnel failed"
            raise ConnectionError(f"SSH tunnel error: {last_line}")

        with _LOCK:
            _TUNNELS[key] = (proc, local_port)
        return local_port


def resolve_rpc_endpoint(h_name, port, host_cfg=None, timeout=4.0):
    """Resolve (h_name, port) to ('127.0.0.1', local_port) if ssh_tunnel is enabled."""
    raw = f"{h_name}:{port}" if port != 31416 else h_name
    t_cfg = get_host_tunnel_config(raw, host_cfg=host_cfg)
    if not t_cfg:
        return h_name, port
    bastion_only = bool(t_cfg.get("ssh_jump")) and not bool(t_cfg.get("ssh_enabled", True))
    local_port = ensure_tunnel(
        h_name,
        port,
        ssh_user=t_cfg.get("ssh_user"),
        ssh_port=t_cfg.get("ssh_port", 22),
        ssh_jump=t_cfg.get("ssh_jump"),
        bastion_forward_only=bastion_only,
        timeout=max(float(timeout), 6.0),
    )
    return "127.0.0.1", local_port


def close_all_tunnels():
    """Terminate all active OpenSSH port-forwarding tunnel processes cleanly."""
    with _LOCK:
        entries = list(_TUNNELS.values())
        _TUNNELS.clear()
    for proc, _port in entries:
        _terminate_proc(proc)


atexit.register(close_all_tunnels)
