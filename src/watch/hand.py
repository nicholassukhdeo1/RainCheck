"""
The hand of the website (RC-37c, D138): a photo of a hand that shows how many clicks a normal user has left.

It bounces around the window like the DVD logo and lies in front of the page without catching a click.
Only website.py uses this for the page, and website_server.py for sending the pictures.
"""

from pathlib import Path

# The one place for its size, in pixels, on every screen.
HAND_HEIGHT = 140
# The address of each picture and its file, by the number of clicks left. They are 250 by 440 pixels, and the
# wrist is at the bottom edge of each, so that the hand does not jump when the number changes.
PICTURES = {f"/hand{clicks}.png": Path(__file__).resolve().parent / f"hand{clicks}.png" for clicks in range(4)}

# A part of the page's one style. The corner is where the hand stands without a script or with reduced motion;
# the script moves it from there. The page's rule for photos would make the pictures smaller, so it is undone here.
STYLE = f"""\
#hand{{position:fixed;right:0;bottom:0;z-index:1;height:{HAND_HEIGHT}px;pointer-events:none;will-change:transform}}
#hand img{{height:{HAND_HEIGHT}px;width:auto;max-width:none;max-height:none;vertical-align:top}}
"""

# It comes before the page's main script, which would replace a picture that failed with words.
# showHand is for that script: it takes the number of clicks left, and ignores anything but 0 to 3.
SCRIPT = """
const showHand = (() => {
  const hand = document.getElementById("hand");
  // the page was made without it, because a picture is missing
  if (!hand) return () => {};
  // in the order of the clicks they stand for
  const pictures = [...hand.children];
  for (const picture of pictures) {
    // it did not arrive. a hand that could be missing one number is worse than none
    if (picture.complete && !picture.naturalWidth) hand.remove();
    else picture.addEventListener("error", () => hand.remove());
  }

  const still = matchMedia("(prefers-reduced-motion: reduce)");
  // the hand's place from the window's top left corner; it sets out from the bottom right one, where the style puts it
  let x = Infinity;
  let y = Infinity;
  // pixels per second
  let sideways = 75;
  let down = 58;
  let last;
  let frame;
  function move(now) {
    if (!hand.isConnected) return;
    // by the time that has passed, so it is as fast on every screen; a hidden tab gets no frames for a long time
    const passed = last === undefined ? 0 : Math.min((now - last) / 1000, 0.1);
    last = now;
    x += sideways * passed;
    y += down * passed;
    // asked each time, because the window may have changed
    const right = document.documentElement.clientWidth - hand.offsetWidth;
    const bottom = document.documentElement.clientHeight - hand.offsetHeight;
    if (x <= 0) { x = 0; sideways = Math.abs(sideways); }
    if (x >= right) { x = right; sideways = -Math.abs(sideways); }
    if (y <= 0) { y = 0; down = Math.abs(down); }
    if (y >= bottom) { y = bottom; down = -Math.abs(down); }
    hand.style.transform = `translate(${x - right}px, ${y - bottom}px)`;
    frame = requestAnimationFrame(move);
  }
  function begin() {
    cancelAnimationFrame(frame);
    last = undefined;
    if (still.matches) hand.style.transform = "";
    else frame = requestAnimationFrame(move);
  }
  still.addEventListener("change", begin);
  begin();

  return clicks => {
    if (!pictures[clicks]) return;
    for (const picture of pictures) picture.hidden = picture !== pictures[clicks];
    hand.setAttribute("aria-label", clicks + (clicks === 1 ? " click" : " clicks"));
  };
})();
"""


def html(clicks: int) -> str:
    """The hand for this number of clicks left, from 0 to 3, or nothing when one of its files is missing.

    All four pictures are on the page, so that the hand never disappears while it changes. A screen reader
    gets them as one image with one name. It is not a div, because the page's script takes every div for a listing.
    """
    if not all(file.is_file() for file in PICTURES.values()):
        return ""
    pictures = "".join(
        f'<img src="{address}" alt="" width="250" height="440" decoding="sync"{"" if shown == clicks else " hidden"}>'
        for shown, address in enumerate(PICTURES)
    )
    return f'<span id="hand" role="img" aria-label="{clicks} click{"" if clicks == 1 else "s"}">{pictures}</span>'
