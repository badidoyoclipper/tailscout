#!/usr/bin/env python3
"""Render the TailScout demo video (<=3 min) from fresh live outputs.

Scenes are PIL cards (1920x1080) timed to per-scene TTS narration in
demo/assets/voiceN.mp3, assembled with ffmpeg (fade in/out per scene,
burned-in captions). Data shown is the real 12 Dec 2026 patrol/screen/
pricecheck output captured in demo/assets/*.txt.
"""

from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
FRAMES = ROOT / "frames"
FRAMES.mkdir(exist_ok=True)

W, H = 1920, 1080
BG = (11, 15, 20)
PANEL = (18, 25, 34)
BORDER = (42, 54, 68)
TEXT = (232, 238, 242)
MUTED = (138, 151, 165)
GREEN = (46, 204, 113)
RED = (231, 76, 60)
AMBER = (241, 196, 15)
BLUE = (52, 152, 219)

SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_B = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def base() -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img, "RGBA")
    # subtle top accent line
    d.rectangle([0, 0, W, 6], fill=GREEN)
    return img, d


def center(d, y, text, fnt, fill=TEXT):
    w = d.textlength(text, font=fnt)
    d.text(((W - w) / 2, y), text, font=fnt, fill=fill)
    return y + fnt.size


def panel(d, box, fill=PANEL, outline=BORDER, radius=24):
    d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=2)


def badge(d, x, y, text, color, fnt):
    tw = d.textlength(text, font=fnt)
    d.rounded_rectangle([x, y, x + tw + 44, y + fnt.size + 26], radius=(fnt.size + 26) // 2, fill=color)
    d.text((x + 22, y + 11), text, font=fnt, fill=(10, 14, 18))
    return x + tw + 44


def caption(d, text: str):
    lines = textwrap.wrap(text, width=92)[:3]
    box_h = 46 + len(lines) * 44
    d.rounded_rectangle([140, H - box_h - 28, W - 140, H - 28], radius=18, fill=(0, 0, 0, 185))
    y = H - box_h + 4
    for ln in lines:
        w = d.textlength(ln, font=font(SANS, 34))
        d.text(((W - w) / 2, y), ln, font=font(SANS, 34), fill=(255, 255, 255))
        y += 44


def heading(d, kicker: str, title: str):
    d.text((140, 70), kicker, font=font(BOLD, 34), fill=GREEN)
    d.text((140, 118), title, font=font(BOLD, 64), fill=TEXT)


# ---------------------------------------------------------------- scenes

def scene1():
    img, d = base()
    center(d, 250, "TailScout", font(BOLD, 170))
    center(d, 460, "Autonomous due diligence for Solana's long tail", font(SANS, 52), MUTED)
    center(d, 545, "Powered by CoinGecko data", font(BOLD, 44), GREEN)
    chips = ["SCOUT", "SCREEN", "MEMO", "PRICE-CHECK", "PATROL"]
    fnt = font(BOLD, 36)
    total = sum(d.textlength(c, font=fnt) + 70 for c in chips) - 24
    x = (W - total) / 2
    for c in chips:
        x = badge(d, x, 670, c, (32, 44, 58), fnt) + 24
        # recolor chip text to light (badge() draws dark text on light fills)
    # redraw chip labels in light color
    x = (W - total) / 2
    for c in chips:
        tw = d.textlength(c, font=fnt)
        d.text((x + 22, 681), c, font=fnt, fill=TEXT)
        x += tw + 70
    caption(d, "Solana mints thousands of new tokens every day. Most of them are traps. TailScout scouts the long tail, screens every candidate, and refuses trades that don't check out.")
    return img


def scene2():
    img, d = base()
    heading(d, "PATROL · EVERY 2 HOURS", "It works on its own")
    rows = [
        ("Catecoin (CATE)", "PASS", GREEN, "$1,228,482", "WATCH → PASS"),
        ("Ponke (PONKE)", "FAIL", RED, "$975,812", "mint · holders"),
        ("STONK (STONK)", "PASS", GREEN, "$956,099", "WATCH → PASS"),
        ("Claudia (CLAUDIA)", "PASS", GREEN, "$498,020", "WATCH → PASS"),
        ("Super Inu (SI)", "PASS", GREEN, "$462,169", "WATCH → PASS"),
    ]
    panel(d, [140, 240, W - 140, 800])
    d.text((190, 272), "This morning's patrol — 15 scouted, top 5 screened automatically", font=font(SANS, 36), fill=MUTED)
    y = 350
    for name, verdict, color, reserve, note in rows:
        d.text((190, y), name, font=font(BOLD, 42), fill=TEXT)
        badge(d, 900, y - 4, verdict, color, font(BOLD, 34))
        d.text((1150, y + 2), reserve, font=font(MONO, 38), fill=TEXT)
        d.text((1450, y + 6), note, font=font(SANS, 32), fill=AMBER if "→" in note else RED)
        y += 86
    caption(d, "Every two hours TailScout patrols CoinGecko's trending and newest pools, screens the top five, remembers every verdict — and flags every change.")
    return img


def _screen_card(d, title, verdict, vcolor, rows, callout):
    heading(d, "SCREEN · SIX HARD GATES", title)
    panel(d, [140, 240, 1240, 820])
    y = 285
    for label, status, detail in rows:
        color = GREEN if status == "PASS" else RED
        d.ellipse([190, y + 8, 222, y + 40], fill=color)
        d.text((245, y), label, font=font(BOLD, 40), fill=TEXT)
        d.text((245, y + 50), detail, font=font(SANS, 32), fill=MUTED)
        y += 92
    badge(d, 1330, 330, f"VERDICT: {verdict}", vcolor, font(BOLD, 44))
    for i, ln in enumerate(textwrap.wrap(callout, width=26)):
        d.text((1330, 450 + i * 52), ln, font=font(SANS, 40), fill=TEXT)


def scene3():
    img, d = base()
    _screen_card(
        d, "Blip — passes all six", "PASS", GREEN,
        [
            ("Mint authority", "PASS", "Revoked — supply can't be inflated"),
            ("Freeze authority", "PASS", "Revoked — holders can't be frozen"),
            ("Liquidity", "PASS", "$18,116 in the top pool (min $10,000)"),
            ("Pool activity", "PASS", "1,170 trades in 24h · 497 traders"),
            ("Holder concentration", "PASS", "Top 10 hold 46.0% (max 50%)"),
        ],
        "Authorities proven on-chain, holders from CoinGecko top_holders.",
    )
    caption(d, "Six hard gates: authorities proven from the Solana mint account, liquidity, activity, age, and holder concentration. Blip passes all six.")
    return img


def scene4():
    img, d = base()
    _screen_card(
        d, "Zcash — one failure fails all", "FAIL", RED,
        [
            ("Mint authority", "FAIL", "STILL LIVE — supply can be inflated"),
            ("Freeze authority", "PASS", "Revoked — holders can't be frozen"),
            ("Liquidity", "PASS", "$3,047,105 in the top pool"),
            ("Pool activity", "PASS", "30,000+ trades in 24h"),
            ("Holder concentration", "PASS", "Top 10 hold 36.9% (max 50%)"),
        ],
        "$3.0M of liquidity. Five gates pass. Still FAIL.",
    )
    caption(d, "Gates, not scores. Zcash on Solana passes five gates with three million dollars of liquidity — but its mint authority is still live. Fail.")
    return img


def scene5():
    img, d = base()
    heading(d, "PRICE-CHECK · THE AGENT GUARDS ITSELF", "It refuses its own trade")
    panel(d, [140, 260, W - 140, 800])
    d.text((200, 310), "Buy with 2.0 SOL via Jupiter", font=font(BOLD, 44), fill=TEXT)
    rows = [
        ("Market price (CoinGecko)", "$0.00000942", TEXT),
        ("This quote would pay (Jupiter)", "$0.00000981", AMBER),
        ("Difference", "+4.20%", RED),
        ("Block threshold", "±4.0%", MUTED),
    ]
    y = 405
    for label, value, color in rows:
        d.text((200, y), label, font=font(SANS, 42), fill=MUTED)
        w = d.textlength(value, font=font(MONO_B, 52))
        d.text((W - 200 - w, y - 6), value, font=font(MONO_B, 52), fill=color)
        y += 80
    badge(d, 200, 715, "VERDICT: BLOCK — DO NOT EXECUTE", RED, font(BOLD, 40))
    caption(d, "Before any trade, TailScout compares the executable Jupiter quote against CoinGecko's market price. Four point two percent above market: block.")
    return img


def scene6():
    img, d = base()
    heading(d, "TELEGRAM · @sibondet_bot", "Live verdict cards, grounded numbers")
    # phone-ish card
    panel(d, [240, 250, 1020, 830], fill=(14, 22, 33))
    d.text((300, 295), "Blip (Blip)", font=font(BOLD, 44), fill=TEXT)
    d.text((300, 360), "Verdict: PASS — 6/6 passed", font=font(BOLD, 38), fill=GREEN)
    lines = [
        "Mint authority — Revoked",
        "Freeze authority — Revoked",
        "Liquidity — $18,116",
        "Holder concentration — 46.0%",
    ]
    y = 450
    for ln in lines:
        d.ellipse([300, y + 6, 328, y + 34], fill=GREEN)
        d.text((350, y), ln, font=font(SANS, 38), fill=TEXT)
        y += 72
    d.rounded_rectangle([300, y + 6, 960, y + 92], radius=14, fill=(24, 33, 46))
    d.text((325, y + 24), "Data sources — tap to expand", font=font(SANS, 34), fill=MUTED)
    # right column
    cmds = ["/scout", "/screen", "/memo", "/pricecheck"]
    y = 300
    for c in cmds:
        d.text((1140, y), c, font=font(MONO_B, 48), fill=BLUE)
        y += 84
    for i, ln in enumerate(textwrap.wrap("Every number carries the endpoint it came from. No data? It says so. It never estimates.", width=30)):
        d.text((1140, y + 30 + i * 52), ln, font=font(SANS, 40), fill=TEXT)
    caption(d, "Live in Telegram as clean verdict cards. And every number carries the endpoint it came from. If the data isn't there, TailScout says so.")
    return img


def scene7():
    img, d = base()
    center(d, 300, "TailScout", font(BOLD, 150))
    center(d, 500, "Scouts on its own.", font(SANS, 56), TEXT)
    center(d, 580, "Answers grounded in CoinGecko data.", font(SANS, 56), TEXT)
    center(d, 660, "Knows when to say no.", font(BOLD, 56), GREEN)
    caption(d, "TailScout. An agent that scouts on its own, answers grounded in CoinGecko data, and knows when to say no.")
    return img


SCENES = [scene1, scene2, scene3, scene4, scene5, scene6, scene7]


def duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]
    )
    return float(out.strip())


def main() -> None:
    segments = []
    for i, make in enumerate(SCENES, 1):
        img = make()
        frame = FRAMES / f"scene{i}.png"
        img.save(frame)
        voice = ASSETS / f"voice{i}.mp3"
        dur = duration(voice) + 0.6
        seg = FRAMES / f"seg{i}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-loop", "1", "-i", str(frame), "-i", str(voice),
                "-t", f"{dur:.2f}", "-r", "30",
                "-vf", f"fade=t=in:st=0:d=0.4,fade=t=out:st={dur - 0.4:.2f}:d=0.4,format=yuv420p",
                "-af", "apad=pad_dur=0.6",
                "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                "-c:a", "aac", "-b:a", "160k", "-shortest", str(seg),
            ],
            check=True, capture_output=True,
        )
        segments.append(seg)
        print(f"scene {i}: {dur:.1f}s")
    listing = FRAMES / "concat.txt"
    listing.write_text("".join(f"file '{s.name}'\n" for s in segments))
    out = ROOT / "tailscout-demo.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)],
        check=True, capture_output=True, cwd=FRAMES,
    )
    loud = ROOT / "tailscout-demo-loud.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(out), "-c:v", "copy",
         "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k", str(loud)],
        check=True, capture_output=True,
    )
    loud.replace(out)
    print(f"TOTAL {duration(out):.1f}s -> {out} ({out.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
