"""Read-only location diagnostics for one exact staged ABI probe; never overrides it."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

_PROBE_SHA="081dd98641b10af437617b1360620c933b4c6d65c579379cfedd1e1b8edc8ee1"
_PLUGIN="/gpustack/deeplink/staged-plugin"
_SITE="/usr/local/lib/python3.12/site-packages"
_DIST=_SITE+"/vllm-0.33.0+dtk2610.torch2130.2612042108.g6d95a5.dist-info"
_KNOWN={
    "/opt":"opt-parent","/opt/deeplink":"role-parent","/opt/deeplink/role.py":"role-program",
    "/gpustack":"gpustack-parent","/gpustack/deeplink":"staged-parent",_PLUGIN:"staged-plugin-root",
    **{_PLUGIN+"/"+leaf:"plugin-"+leaf for leaf in
        ("kv_d_stage.py","kv_p_stage.py","kv_tensor.py","kv_wire.py")},
    _SITE:"engine-site",_SITE+"/vllm":"engine-package",_SITE+"/vllm/__init__.py":"engine-init",
    _DIST:"engine-dist-info",_DIST+"/METADATA":"engine-METADATA",_DIST+"/RECORD":"engine-RECORD",
    "/tmp":"private-tmp",
}


def category(value, anchors):
    if isinstance(value,bytes):
        value=os.fsdecode(value)
    if not isinstance(value,str) or not value.startswith("/"):
        return "relative-or-unspecified"
    path=os.path.normpath(value)
    if path in anchors:
        return anchors[path]
    for root,name in (
        (_PLUGIN,"staged-plugin-content"),(_DIST,"engine-dist-info-content"),
        (_SITE+"/vllm","engine-module"),(_SITE+"/torch","torch-module"),
        ("/opt/deeplink","role-artifact"),("/opt/hyhal","vendor-hyhal-library"),
        ("/opt/dtk","vendor-dtk-library"),("/opt/mpi","vendor-mpi-library"),
        ("/tmp","private-tmp-content"),("/root","root-home"),
        ("/dev","device-fs"),("/proc","proc-fs"),("/sys","sys-fs"),
        ("/usr/local/lib/python3.12","python-runtime"),
    ):
        if path==root or path.startswith(root+"/"):
            return name
    return "other-absolute-path"


def access(path, name):
    try:
        mode=os.lstat(path)
        return {"label":name,"uid":mode.st_uid,"gid":mode.st_gid,
                "mode":format(stat.S_IMODE(mode.st_mode),"04o"),
                "symlink":stat.S_ISLNK(mode.st_mode),
                "read":os.access(path,os.R_OK),
                "search":os.access(path,os.X_OK) if stat.S_ISDIR(mode.st_mode) else None}
    except OSError as exc:
        return {"label":name,"errno":exc.errno,"error":type(exc).__name__}


def frame_summary(tb, anchors):
    frames=[]
    while tb is not None:
        c=tb.tb_frame.f_code
        function=c.co_name if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}",c.co_name) else "<module>"
        module=(c.co_filename if c.co_filename in
                ("<frozen importlib._bootstrap>","<frozen importlib._bootstrap_external>")
                else category(c.co_filename,anchors))
        frames.append({"module_category":module,"function":function,"line":tb.tb_lineno})
        tb=tb.tb_next
    return frames[-12:]


def emit(exc, tb, anchors, origin):
    doc={"event":"staged-abi-permission","origin":origin,"errno":exc.errno,
         "path_category":category(exc.filename,anchors),
         "path2_category":category(exc.filename2,anchors) if exc.filename2 is not None else None,
         "euid":os.geteuid(),"egid":os.getegid(),"frames":frame_summary(tb,anchors),
         "fixed_path_access":[access(path,label) for path,label in anchors.items()]}
    print(json.dumps(doc,sort_keys=True),file=sys.stderr,flush=True)


def launch(probe, args):
    probe=os.path.abspath(probe)
    audit=os.path.dirname(probe)
    anchors={**_KNOWN,audit:"audit-root",probe:"audited-probe",
             os.path.join(audit,"staged-plugin-pins.json"):"audit-plugin-pins"}
    try:
        with open(probe,"rb") as handle:
            program=handle.read(128*1024+1)
    except PermissionError as exc:
        emit(exc,exc.__traceback__,anchors,"wrapper-could-not-read-probe")
        raise SystemExit(2) from None
    if len(program)>128*1024 or sha256(program).hexdigest()!=_PROBE_SHA:
        raise SystemExit("unexpected audited probe bytes")
    code=compile(program,probe,"exec")

    # Observe only the audited main catching PermissionError; internal caught
    # fallback errors elsewhere in imports do not count as the failing cause.
    def local(frame,event,payload):
        if event=="exception":
            _,exc,tb=payload
            if isinstance(exc,PermissionError):
                emit(exc,tb,anchors,"audited-probe-main")
        return local

    def trace(frame,event,payload):
        if event=="call" and frame.f_code.co_filename==probe and frame.f_code.co_name=="main":
            frame.f_trace_lines=False
            frame.f_trace_opcodes=False
            return local
        return None

    old_trace=sys.gettrace()
    old_args=sys.argv
    old_path=sys.path[:]
    sys.argv=[probe,*args]
    if sys.path:
        sys.path[0]=audit
    else:
        sys.path.append(audit)
    try:
        sys.settrace(trace)
        exec(code,{"__name__":"__main__","__file__":probe,"__package__":None})
    finally:
        sys.settrace(old_trace)
        sys.argv=old_args
        sys.path[:]=old_path


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe",required=True)
    parser.add_argument("probe_arguments",nargs=argparse.REMAINDER)
    opts=parser.parse_args()
    actual=opts.probe_arguments
    if actual and actual[0]=="--":
        actual=actual[1:]
    launch(opts.probe,actual)
