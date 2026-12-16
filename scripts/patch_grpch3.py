"""Give the http3.Server a (discarding) logger.

quic-go v0.48.2 dereferences a nil logger in http3 responseWriter.flushTrailers
when a peer resets a stream before the gRPC trailers are written, which crashes
the whole server. Agents in experiment M open and close many streams, so the
Edge Master would hit this. Adding a logger changes nothing else. Idempotent.
"""
import sys
p = sys.argv[1]
s = open(p).read()
if "slog.NewTextHandler(io.Discard" in s:
    print("grpch3.go: already patched"); sys.exit(0)
a = "\t\t\tQUICConfig: QUICConfig(),\n\t\t},\n\t\tconn: pc,"
if s.count(a) != 1:
    sys.exit("grpch3.go: 패치 위치를 찾지 못함 (파일이 예상과 다름)")
s = s.replace(a, "\t\t\tQUICConfig: QUICConfig(),\n\t\t\tLogger:     slog.New(slog.NewTextHandler(io.Discard, nil)),\n\t\t},\n\t\tconn: pc,")
for imp in ('"io"', '"log/slog"'):
    if imp not in s:
        s = s.replace("import (\n", "import (\n\t" + imp + "\n", 1)
open(p, "w").write(s)
print("grpch3.go: logger added")
