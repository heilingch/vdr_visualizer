#!/usr/bin/env python3
"""
Record an NMEA 0183 TCP stream (e.g. SignalK on port 10110) into the
CSV-style VDR format:

    # timestamp_format: EPOCH_MILLIS
    # Created at: Mon Mar  9 21:09:34 2026

    received_at,protocol,source,msg_type,raw_data
    1773086975651,NMEA0183,UDP:localhost:10110,GPALL,"$GPRMC,...*70<0D><0A>"

Runs independently of OpenCPN. Reconnects automatically if the server
restarts. One new file per start of the script.

Usage:
    ./nmea_vdr_recorder.py [--host localhost] [--port 10110]
                           [--outdir ~/vdr] [--source-label UDP:localhost:10110]
"""
import argparse
import os
import socket
import sys
import time


def msg_type(line: str) -> str:
    # In your sample, msg_type = first two characters after '$' + "ALL"
    # ($GPRMC -> GPALL, $IIHDG -> IIALL, $VHW -> VHALL, $WIMWV -> WIALL).
    return line[1:3] + "ALL"


def open_file(outdir: str):
    os.makedirs(outdir, exist_ok=True)
    name = time.strftime("vdr_%Y%m%d_%H%M%S.csv")
    path = os.path.join(outdir, name)
    f = open(path, "a", encoding="ascii", errors="replace", newline="\n")
    f.write("# timestamp_format: EPOCH_MILLIS\n")
    f.write("# Created at: %s\n" % time.ctime())
    f.write("\n")
    f.write("received_at,protocol,source,msg_type,raw_data\n")
    f.flush()
    print("Recording to", path, flush=True)
    return f


def record(f, source: str, raw: bytes):
    line = raw.decode("ascii", errors="replace").strip("\r\n ")
    if not line or line[0] not in "$!":
        return
    ts = int(time.time() * 1000)
    data = line.replace('"', '""') + "<0D><0A>"
    f.write('%d,NMEA0183,%s,%s,"%s"\n' % (ts, source, msg_type(line), data))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=10110)
    ap.add_argument("--outdir", default=os.path.expanduser("~/vdr"))
    ap.add_argument("--source-label", default=None,
                    help="text written into the 'source' column "
                         "(default: TCP:<host>:<port>)")
    args = ap.parse_args()
    source = args.source_label or "TCP:%s:%d" % (args.host, args.port)

    f = open_file(args.outdir)
    last_flush = time.time()
    delay = 1
    while True:
        try:
            with socket.create_connection((args.host, args.port), timeout=10) as s:
                s.settimeout(30)
                print("Connected to %s:%d" % (args.host, args.port), flush=True)
                delay = 1
                buf = b""
                while True:
                    chunk = s.recv(4096)
                    if not chunk:
                        raise ConnectionError("server closed connection")
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        record(f, source, raw)
                    if time.time() - last_flush >= 1:
                        f.flush()
                        last_flush = time.time()
        except (OSError, ConnectionError) as e:
            f.flush()
            print("Connection problem: %s; retrying in %ds" % (e, delay),
                  file=sys.stderr, flush=True)
            time.sleep(delay)
            delay = min(delay * 2, 15)


if __name__ == "__main__":
    main()
