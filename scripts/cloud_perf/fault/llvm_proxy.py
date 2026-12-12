"""Optional generic LLVM control experiment. NOT Vodka's custom passes or DXIL.
Uses only the platform LLVM 19 installation; input is the fixed test below.
"""
import ctypes as c
from ctypes.util import find_library
from difflib import unified_diff

p, s, i, n = c.c_void_p, c.c_char_p, c.c_int, c.c_size_t
lib = c.CDLL(find_library("LLVM-19") or "libLLVM.so.19.1")


def bind(name, result, *args):
    f = getattr(lib, "LLVM" + name)
    f.restype, f.argtypes = result, args
    return f


context = bind("ContextCreate", p)
free_context = bind("ContextDispose", None, p)
buffer = bind("CreateMemoryBufferWithMemoryRangeCopy", p, s, n, s)
parse = bind("ParseIRInContext", i, p, p, c.POINTER(p), c.POINTER(p))
verify = bind("VerifyModule", i, p, i, c.POINTER(p))
render = bind("PrintModuleToString", p, p)
free_msg = bind("DisposeMessage", None, p)
free_mod = bind("DisposeModule", None, p)
options = bind("CreatePassBuilderOptions", p)
free_options = bind("DisposePassBuilderOptions", None, p)
run = bind("RunPasses", p, p, s, p, p)
error_text = bind("GetErrorMessage", p, p)
free_error = bind("DisposeErrorMessage", None, p)
get_version = bind("GetVersion", None, p, p, p)


def model(guarded):
    address = """  %place = urem i32 %page, 4095
  %slot = add i32 %place, 1
  %offset = shl i32 %slot, 2
"""
    return f"""declare void @note(i32, i32)
define void @fixture(i32 %page, i32 %copy, i1 %active) {{
entry:
  %missing = icmp eq i32 %copy, 0
  %write = and i1 %active, %missing
{'' if guarded else address}  br i1 %write, label %fault, label %join
fault:
{address if guarded else ''}  call void @note(i32 %offset, i32 %page)
  br label %join
join:
  ret void
}}
"""


def optimise(source):
    ctx, opts = context(), options()
    mod, err = p(), p()
    try:
        raw = source.encode()
        buf = buffer(raw, len(raw), b"fault-proxy")
        if parse(ctx, buf, c.byref(mod), c.byref(err)):
            raise ValueError(c.string_at(err).decode())
        for phase in ("input", "output"):
            if phase == "output":
                error = run(mod, b"default<O2>", None, opts)
                if error:
                    msg = error_text(error)
                    try:
                        raise ValueError(c.string_at(msg).decode())
                    finally:
                        free_error(msg)
            if verify(mod, 2, c.byref(err)):
                raise ValueError(c.string_at(err).decode())
            if err:
                free_msg(err)
                err = p()
        text = render(mod)
        try:
            return c.string_at(text).decode()
        finally:
            free_msg(text)
    finally:
        if err:
            free_msg(err)
        if mod:
            free_mod(mod)
        free_options(opts)
        free_context(ctx)


if __name__ == "__main__":
    version = [c.c_uint() for _ in range(3)]
    get_version(*(c.byref(x) for x in version))
    print("Generic LLVM", ".".join(str(x.value) for x in version),
          "default<O2>; no target machine. Not the shader compiler.")
    before = [model(g) for g in (False, True)]
    after = [optimise(x) for x in before]
    print("Verified both inputs and outputs. Input differences:")
    print("".join(unified_diff(*[x.splitlines(True) for x in before], "early", "guarded")))
    print("EARLY after O2:\n" + after[0])
    if after[0] == after[1]:
        print("GUARDED after O2: identical to EARLY after O2.")
    else:
        print("GUARDED after O2:\n" + after[1])
