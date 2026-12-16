from __future__ import annotations
import errno, os
from types import SimpleNamespace
import io_scanner

class S:
 def __init__(self): self.b=[]; self.samples=[]; self.running=False
 def reset_scan(self): self.b.clear(); self.running=False
 def set_active_block_size(self, _): pass
 def set_visual_scan_range(self, *a, **k): pass
 def set_scan_profile_meta(self, *a, **k): pass
 def set_scan_timing(self, *a, **k): pass
 def set_scan_running(self, v): self.running=bool(v)
 def append_scan_batch(self, batch, progress_pct, eta_text, running=None): self.b.append((list(batch), float(progress_pct), str(eta_text), bool(running)))

class F:
 def __init__(self, o): self.o=o
 def readinto(self, mv):
  if self.o and self.o[-1]==0: raise OSError(errno.EIO, "UNC")
  mv[:len(mv)]=b"\x00"*len(mv); return len(mv)
 def close(self): pass

def test_unc_skips_1mib_and_keeps_measured_eta(monkeypatch):
 st=S(); sc=io_scanner.DirectIoScanner(store=st); o=[]
 cfg=io_scanner.ScanConfig(block_size=4096, align=4096, batch_size=1, start_lba=0, max_bytes=2*1024*1024)
 prof=SimpleNamespace(drive_type="HDD", is_usb=True, short_label=lambda: "HDD")
 monkeypatch.setattr(io_scanner, "detect_device_profile", lambda _: prof)
 monkeypatch.setattr(io_scanner, "ensure_device_baseline", lambda *a, **k: (5.0, False))
 monkeypatch.setattr(io_scanner, "threshold_for_block_size", lambda *a, **k: 50.0)
 monkeypatch.setattr(io_scanner, "_get_block_device_size_bytes", lambda *a: 2*1024*1024)
 monkeypatch.setattr(os, "open", lambda *a, **k: 77)
 monkeypatch.setattr(os, "close", lambda *a: None)
 monkeypatch.setattr(os, "lseek", lambda fd, pos, how: o.append(pos) or pos if how==os.SEEK_SET else pos)
 monkeypatch.setattr(io_scanner.io, "FileIO", lambda fd, mode="r", closefd=False: F(o))
 state = {"n": 0}
 def fake_ns():
  state["n"] += 1
  if state["n"] <= 2: return 1_000_000_000
  if state["n"] == 3: return 5_000_000_000
  return 5_000_000_000 + state["n"] * 20_000_000
 monkeypatch.setattr(io_scanner.time, "perf_counter_ns", fake_ns)
 sc.start("/dev/fake_sda", config=cfg); sc._thread.join(timeout=2.0)
 samp=[s for b, *_ in st.b for s in b]
 assert len(samp)>=2 and samp[0].status=="UNC" and samp[0].lba==0
 assert 1024*1024 in o and samp[1].lba==(1024*1024)//512
 assert any(eta!="00:00" for _, _, eta, run in st.b if run)


def test_unc_near_end_offset_clamps_and_finishes(monkeypatch):
 st=S(); sc=io_scanner.DirectIoScanner(store=st); o=[]; end_b=1024*1024+4096
 cfg=io_scanner.ScanConfig(block_size=4096, align=4096, batch_size=1, start_lba=0, max_bytes=end_b)
 prof=SimpleNamespace(drive_type="HDD", is_usb=True, short_label=lambda: "HDD")
 [setattr(io_scanner, k, v) for k,v in [("detect_device_profile", lambda _: prof), ("ensure_device_baseline", lambda *a,**k: (5.0, False)), ("threshold_for_block_size", lambda *a,**k: 50.0), ("_get_block_device_size_bytes", lambda *a: end_b)]]
 os.open=lambda *a,**k: 77; os.close=lambda *a: None; os.lseek=lambda fd,pos,how: o.append(pos) or pos
 F2=SimpleNamespace(readinto=lambda mv: (_ for _ in ()).throw(OSError(errno.EIO,"UNC")) if o and o[-1]==1024*1024 else (mv.__setitem__(slice(0,len(mv)), b"\x00"*len(mv)) or len(mv)), close=lambda: None)
 io_scanner.io.FileIO=lambda *a,**k: F2; c={"n":0}; io_scanner.time.perf_counter_ns=lambda: (c.__setitem__("n",c["n"]+1), 10**9 if c["n"]<=2 else 5*10**9+c["n"]*10**7)[1]
 sc.start("/dev/fake_sda", config=cfg); sc._thread.join(timeout=2.0)
 samp=[s for b,*_ in st.b for s in b]; unc=[s for s in samp if s.status=="UNC"]
 assert unc and unc[-1].lba==(1024*1024)//512 and max(o)<end_b and st.b and st.running is False


def test_resume_after_unc_skip(monkeypatch):
 st=S(); sc=io_scanner.DirectIoScanner(store=st); o=[]
 cfg=io_scanner.ScanConfig(block_size=4096, align=4096, batch_size=1, start_lba=0, max_bytes=2*1024*1024)
 prof=SimpleNamespace(drive_type="HDD", is_usb=True, short_label=lambda: "HDD")
 [setattr(io_scanner, k, v) for k,v in [("detect_device_profile", lambda _: prof), ("ensure_device_baseline", lambda *a,**k: (5.0, False)), ("threshold_for_block_size", lambda *a,**k: 50.0), ("_get_block_device_size_bytes", lambda *a: 2*1024*1024)]]
 os.open=lambda *a,**k: 77; os.close=lambda *a: None; os.lseek=lambda fd,pos,how: o.append(pos) or pos
 F3=SimpleNamespace(readinto=lambda mv: (_ for _ in ()).throw(OSError(errno.EIO,"UNC")) if o and o[-1]==0 else (mv.__setitem__(slice(0,len(mv)), b"\x00"*len(mv)) or len(mv)), close=lambda: None)
 io_scanner.io.FileIO=lambda *a,**k: F3; c={"n":0}; io_scanner.time.perf_counter_ns=lambda: (c.__setitem__("n",c["n"]+1), 10**9 if c["n"]<=2 else 5*10**9+c["n"]*10**7)[1]
 sc._last_device_path="/dev/fake_sda"; sc._resume_offset=1024*1024; sc._next_sample_idx=1; sc._paused=True; st.samples=[SimpleNamespace(index=0, lba=0, status="UNC")]
 assert sc.can_resume("/dev/fake_sda") is True
 sc.start("/dev/fake_sda", config=cfg, resume=True); sc._thread.join(timeout=2.0)
 assert o and o[0] == 1024*1024 and st.b and st.running is False
