# -*- coding: utf-8 -*-
"""
单实例保护。

工具没必要同时开两个 —— 重复打开不光占资源，更麻烦的是两个实例会抢
同一个输出目录和同一个 state.json。所以第二个实例要做的是：
**把已经在跑的那个实例的窗口叫到前面来，然后自己退出**。

实现用本地回环端口上的一个小握手，而不是平台专属 API：

  1. 第一个实例在 127.0.0.1 的固定端口上监听
  2. 后来的实例连上去发一句约定口令，收到正确应答才确认"确实是它"
  3. 第一个实例收到口令 → 把主窗口显示并置顶 → 回一句应答

端口万一被别的程序占了也不怕：握手对不上就当没这回事，照常启动
（退化成允许开多个），绝不会把用户挡在门外打不开程序。
"""

import errno
import os
import socket
import sys
import threading
import time
from typing import Callable, Optional

# 随便挑的冷门端口，遇到冲突会自动降级，不影响使用
DEFAULT_PORT = 51823
HANDSHAKE = b"VIDSLIM/SHOW\n"
# 「正常退出」口令：给测试/迭代脚本用的关闭通道。
# 进程收到后走与托盘菜单「退出」相同的清理路径（记住窗口几何、停托盘、
#  Destroy 窗口、logger.shutdown 写 clean 标记），不会被判成闪退。
# 它只是让进程自己走正常退出，不杀进程。
QUIT = b"VIDSLIM/QUIT\n"
ACK = b"VIDSLIM/OK\n"
# 实测：连一个**没有监听**的本地端口时，Windows 给的是超时而不是立即拒绝，
# 所以这个值直接决定"没有实例在跑"时的启动开销（× 尝试次数）。
# 只留给"确实有实例、正在握手"的情况，正常回复是毫秒级的。
_CONNECT_TIMEOUT = 0.5

# 端口探针的超时。**必须远小于 _CONNECT_TIMEOUT**：
# 它的唯一任务是回答"有没有人在听"，没人听时 Windows 会一直等到超时
# 而不是立刻拒绝，所以这个值就是"没有实例时白等的时长"。
_PROBE_TIMEOUT = 0.05

# 重启交接：父进程 spawn 子进程时塞进环境变量的是**它自己的 PID**。
# 子进程看到这个变量就先等父进程真的消失，再去抢端口 ——
# 这样"旧窗口还在读退出流程"的那一秒里，新进程绝不会替它当上"第一个"。
RESTART_ENV = "VIDSLIM_RESTART_OF"
_RESTART_WAIT = 20.0


def _restart_parent_pid() -> Optional[int]:
    """从环境变量里取"该等它先死的 PID"，没有或不合法就返回 None。"""
    raw = (os.environ.get(RESTART_ENV) or "").strip()
    if not raw:
        return None
    try:
        pid = int(raw)
    except ValueError:
        return None
    if pid <= 0 or pid == os.getpid():
        return None
    return pid


def _wait_for_process_exit(pid: int, timeout: float) -> bool:
    """
    等某个进程退出，返回它是否真的没了。

    Windows 用 OpenProcess + WaitForSingleObject：拿到的是**进程对象**的句柄，
    进程一终止信号就置位，不用轮询、也不会因为 PID 被复用而误判。
    （句柄参数必须声明 argtypes —— 64 位下句柄值常大于 2^31，不声明会被截断。）
    """
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            open_process = k32.OpenProcess
            open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            open_process.restype = wintypes.HANDLE
            handle = open_process(0x00100000, False, pid)      # SYNCHRONIZE
            if not handle:
                return True                                     # 已经没了
            try:
                wait = k32.WaitForSingleObject
                wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
                wait.restype = wintypes.DWORD
                return wait(handle, int(timeout * 1000)) == 0   # WAIT_OBJECT_0
            finally:
                k32.CloseHandle(handle)
        except Exception:
            pass            # 走下面的轮询兜底

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _process_alive(pid):
            return True
        time.sleep(0.1)
    return not _process_alive(pid)


def _process_alive(pid: int) -> bool:
    if sys.platform == "win32":
        try:
            import ctypes

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = k32.OpenProcess(0x00100000, False, pid)
            if not handle:
                return False
            k32.CloseHandle(handle)
            return True
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False



class SingleInstance:
    """单实例守卫。用 acquire() 判断自己是不是第一个。"""

    def __init__(self, port: int = DEFAULT_PORT):
        self.port = port
        self._on_show: Optional[Callable[[], None]] = None
        self._on_quit: Optional[Callable[[], None]] = None
        self._server: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._primary = False
        self._stopped = False

    # ------------------------------------------------------------------

    def set_handler(self, on_show: Callable[[], None]) -> None:
        """
        设置"把窗口叫到前面"的回调。

        允许在 acquire() 之后再设置：启动瞬间几乎不可能有第二个实例连进来，
        即便漏掉一次也无妨 —— 用户再点一次就好。
        """
        self._on_show = on_show

    def set_quit_handler(self, on_quit: Callable[[], None]) -> None:
        """注册"请正常退出"回调。

        和 set_handler 一样允许在 acquire() 之后设置；回调必须走程序
        真正的退出路径（与托盘菜单「退出」一致），不能直接杀进程。
        """
        self._on_quit = on_quit

    @property
    def is_primary(self) -> bool:
        return self._primary

    # ------------------------------------------------------------------

    def acquire(self) -> bool:
        """
        尝试成为唯一实例。

        返回 True  = 我是第一个（已开始监听，继续正常启动）
        返回 False = 已有实例在跑（已通知它显示窗口，本进程应当退出）

        **先主动探测、再抢占**，而不是靠"bind 失败"来反推。
        后者在 Windows 上不够可靠（SO_REUSEADDR 的语义与 Linux 不同，
        重复绑定的行为有不确定性），实测会时灵时不灵。

        若是被"重启"拉起来的（环境变量里有父 PID），先等父进程真的退出 ——
        父进程那会儿正在走退出流程，端口还握在它手里。
        """

        parent = _restart_parent_pid()
        if parent is not None:
            # 等不到也不要死撑：下面照常探测，最坏结果是握手把旧窗口叫到
            # 前面、本进程退出 —— 语言没换成，但绝不会多出一个实例。
            _wait_for_process_exit(parent, _RESTART_WAIT)

        # 1. 先问问有没有实例已经在跑
        if self._notify_existing():
            return False

        # 2. 没有 → 自己当第一个，占住端口
        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            server.bind(("127.0.0.1", self.port))
            server.listen(4)
        except OSError:
            # 端口被别的程序占着，而它又不应答我们的口令。
            # 这种情况下不硬拦（否则用户会打不开程序），照常启动。
            return True

        self._server = server
        self._primary = True
        self._thread = threading.Thread(
            target=self._serve, name="vidslim-single", daemon=True)
        self._thread.start()
        return True

    def _notify_existing(self, attempts: int = 2) -> bool:
        """
        连上已有实例并请它显示窗口。返回是否确认是"自己人"。

        试两次是为了覆盖"前一个实例刚双击、还没监听完"的窗口期。

        **但"没有实例"这个最常见的情况必须走快路径。** 直接
        `create_connection` 在没人监听时可能不是被立刻拒绝，而是等到
        timeout —— 两次尝试加上中间的 sleep，最坏 0.5+0.35+0.5 = 1.35 秒，
        全部摊在启动路径上（实测正好是这个数，白等一秒多）。
        所以先探端口在不在监听，不在就直接返回，根本不建连接。
        """
        if not self._port_listening():
            return False
        for index in range(max(1, attempts)):
            if self._notify_once():
                return True
            if index < attempts - 1:
                time.sleep(0.35)
        return False

    def _port_listening(self) -> bool:
        """
        端口上有没有人在监听。几毫秒就返回。

        用**非阻塞 connect**：没有监听者时 Windows 会一直等到超时而不是
        立刻拒绝（见 _CONNECT_TIMEOUT 的注释），阻塞调用会白等一整秒。
        非阻塞下 connect 立刻抛 WSAEWOULDBLOCK，再用 select 极短地等，
        有监听才会变成可写。
        """
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                sock.setblocking(False)
                err = sock.connect_ex(("127.0.0.1", self.port))
                if err == 0:
                    return True
                # WSAEWOULDBLOCK(10035) / EINPROGRESS：连接在进行中，
                # 用 select 看它会不会很快变成可写（有监听才可能）
                if err not in (errno.EWOULDBLOCK, errno.EINPROGRESS,
                               10035):
                    return False
                import select
                _, writable, _ = select.select([], [sock], [], _PROBE_TIMEOUT)
                return bool(writable)
            finally:
                sock.close()
        except OSError:
            return False

    def _notify_once(self) -> bool:
        try:
            conn = socket.create_connection(
                ("127.0.0.1", self.port), timeout=_CONNECT_TIMEOUT)
        except OSError:
            return False

        try:
            conn.settimeout(_CONNECT_TIMEOUT)
            conn.sendall(HANDSHAKE)
            reply = conn.recv(64)
            return reply.strip() == ACK.strip()
        except OSError:
            return False
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _serve(self) -> None:
        while not self._stopped:
            try:
                assert self._server is not None
                conn, _addr = self._server.accept()
            except OSError:
                return

            try:
                conn.settimeout(_CONNECT_TIMEOUT)
                data = conn.recv(64)
                stripped = data.strip()
                if stripped == HANDSHAKE.strip():
                    # 先应答再回调：让后来者尽快退出，不必等窗口显示完
                    try:
                        conn.sendall(ACK)
                    except OSError:
                        pass
                    handler = self._on_show
                    if handler is not None:
                        try:
                            handler()
                        except Exception:
                            pass
                elif stripped == QUIT.strip():
                    # 正常退出口令：先应答，再走与托盘「退出」相同的清理路径
                    try:
                        conn.sendall(ACK)
                    except OSError:
                        pass
                    handler = self._on_quit
                    if handler is not None:
                        try:
                            handler()
                        except Exception:
                            pass
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    @staticmethod
    def send_quit(port: int = DEFAULT_PORT, timeout: float = 6.0) -> bool:
        """
        向正在监听的 VidSlim 实例发「正常退出」口令，返回是否被确认。

        只发口令、不杀进程；对方自己走退出流程。没人在监听或口令没被
        认出来（端口被别的程序占了）返回 False，调用方可以自行退回
        原来的处理方式。超时取 6 秒：Windows 上连一个正在监听的本地
        端口，connect 本身就要 1~2 秒才返回可写，2 秒会在连接建立前
        就超时，口令根本送不到。
        """
        try:
            conn = socket.create_connection(("127.0.0.1", port), timeout=timeout)
        except OSError:
            return False
        try:
            conn.settimeout(timeout)
            conn.sendall(QUIT)
            reply = conn.recv(64)
            return reply.strip() == ACK.strip()
        except OSError:
            return False
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self) -> None:
        self._stopped = True
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
