"""Disposable mock desktop executable for Branch B. Never dispatch real input."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent
font = {"A":"010101111101101","B":"110101110101110","C":"111100100100111"}
glyphs = {v:k for k,v in font.items()}


def frame(text):
    rows = [''.join(font[c][3*i:3*i+3]+'0' for c in text) for i in range(5)]
    return f"P1\n{len(rows[0])} 5\n" + ''.join(' '.join(row)+'\n' for row in rows)


def recognize(pbm):
    # Exact cell classifier. This exercises changing pixels, not Apple Vision.
    lines = pbm.splitlines()
    width = int(lines[1].split()[0])
    pixels = [row.split() for row in lines[2:]]
    return ''.join(glyphs[''.join(''.join(row[x:x+3]) for row in pixels)] for x in range(0,width,4))


def run():
    args = json.load(sys.stdin)
    f = root/"state.json"
    s = json.loads(f.read_text())
    value, cursor = s["value"], s["cursor"]
    context = f"mock-{cursor}-{len(value)}"
    result = dict(ok=True)
    if args["op"] == "observe":
        if args.get("scope") != "dev.vesq.Mock" or args.get("windowID",37) != 37 or args.get("capture") is not False:
            raise ValueError("B mock observation scope invariant")
        pbm = frame(value)
        (root/(value+".pbm")).write_text(pbm)
        result.update(app=args["scope"], windowID=37, accessibility=True, screenRecording=True,
                      focusState={"inputAllowed":True}, operations=["text","key"],
                      ocr=recognize(pbm), context=context)
    elif args.get("context") != context:
        raise ValueError("B mock stale context invariant")
    elif args["op"] == "text":
        s.update(value=value[:cursor]+args["text"]+value[cursor:], cursor=cursor+len(args["text"]))
    elif args["op"] == "key" and args.get("code") == 123 and cursor > 0:
        s["cursor"] -= 1
    else:
        raise ValueError("B unexpected mutation")
    s["calls"].append(dict(args=args, result=result, cursor=s["cursor"], value=s["value"]))
    f.write_text(json.dumps(s))
    print(json.dumps(result))


if __name__ == "__main__":
    run()
