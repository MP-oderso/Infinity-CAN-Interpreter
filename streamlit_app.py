"""
Streamlit app for the conversion of the OneDrive .mat files to Parquet.

Start:  streamlit run streamlit_app.py

First the OneDrive is scanned. The status of every file comes from the database
(conversions.sqlite in sorted_data). Then test days and sessions can be chosen,
by default everything that is not converted yet is selected.

Progress bar: instead of a green bar, the area gets covered with parquet. As soon
as the files are selected, a pile of planks falls down from above and lands below
the bar. Every file has two steps (download and conversion). With every step the
top planks are taken from the pile and laid on the floor, column by column from
left to right. With many files that is one plank per step, with few files several,
so the floor always has enough planks for a real parquet pattern.
"""

from functools import lru_cache
import base64
import math
import random
import time

import streamlit as st

from data_processing.lay_parquet import ParquetConverter, TODO_STATUS

BAR_WIDTH = 720
BAR_HEIGHT = 56
PILE_GAP = 12             # space between the bar and the pile
PILE_HEIGHT = 100         # height of the area below the bar where the pile lies
TOTAL_HEIGHT = BAR_HEIGHT + PILE_GAP + PILE_HEIGHT
PILE_SLOPE = 0.4          # steepness of the pile (height / half width)
PILE_FILL = 0.25          # share of the plank area the pile needs, the planks lie behind each other
PILE_SINK = 0.6           # how far a plank sinks in between the planks below it (share of its thickness)
MAX_PILE_THICKNESS = 12   # thicker planks (only with very few files) are drawn smaller in the pile
MIN_PLANKS = 180          # fewer planks do not give a real parquet pattern in the bar
MAX_PLANKS = 300          # more planks would only be a few pixels wide
MAX_PER_COLUMN = 3        # at most 3 planks above each other
MIN_LENGTH = BAR_HEIGHT / 4               # no plank is shorter than a quarter of the bar height
MIN_JOINT_OFFSET = 0.12 * BAR_HEIGHT      # distance between the joints of neighbouring columns
FALL_SPREAD = 1.5         # seconds between the first and the last plank landing on the pile
FALL_DURATION = 0.6       # seconds one plank needs to fall
WOOD_COLORS = ["#BA7517", "#EF9F27", "#854F0B", "#C8862A", "#E0A04A", "#9C5F14"]
JOINT_COLOR = "#4a2a05"


def plank_count(total):
    # number of planks on the floor: one plank per step if there are enough steps,
    # with few files every step lays several planks, so the floor still looks like parquet
    if total >= MAX_PLANKS:
        return MAX_PLANKS
    per_step = math.ceil(MIN_PLANKS / total)
    return total * per_step


@lru_cache(maxsize=4)
def build_planks(count, seed=31):
    # Floor with exactly 'count' planks. Planks run vertically, the joints are
    # staggered. Fixed seed, so floor and pile look the same on every update.
    rng = random.Random(seed)
    # on average two planks per column, so there are columns with 1, 2 and 3 planks
    columns = max(math.ceil(count / MAX_PER_COLUMN), min(count, round(count / 2)))
    column_width = BAR_WIDTH / columns

    # every column gets at least one plank, the rest is spread randomly. A column only gets
    # a third plank if its neighbours do not have three, otherwise the joints of both
    # columns would be at almost the same height.
    per_column = [1] * columns
    extra = count - columns
    for _ in range(1000 * count):
        if extra == 0:
            break
        c = rng.randrange(columns)
        neighbours = per_column[max(0, c - 1):c] + per_column[c + 1:c + 2]
        if per_column[c] == MAX_PER_COLUMN or (per_column[c] == MAX_PER_COLUMN - 1 and MAX_PER_COLUMN in neighbours):
            continue
        per_column[c] += 1
        extra -= 1

    planks = []
    previous_column, previous_joints = [], []
    for c, k in enumerate(per_column):
        joints = place_joints(k, previous_joints, rng)
        edges = [0.0] + joints + [BAR_HEIGHT]
        column = []
        for top, bottom in zip(edges, edges[1:]):
            # a plank never has the colour of a plank it touches: the one above it and
            # the planks of the column before at the same height
            touching = [p["color"] for p in previous_column if p["y"] < bottom and top < p["y"] + p["h"]]
            if column:
                touching.append(column[-1]["color"])
            color = rng.choice([wood for wood in WOOD_COLORS if wood not in touching])
            column.append({"x": c * column_width, "y": top, "w": column_width, "h": bottom - top,
                           "color": color})
        planks.extend(column)
        previous_column, previous_joints = column, joints

    build_pile(planks, rng)
    return planks


def place_joints(k, previous_joints, rng):
    # heights of the k-1 joints in a column of k planks: random, but no plank is shorter
    # than MIN_LENGTH and the joints are not next to the joints of the column before
    best, best_gap = [], -1.0
    for _ in range(50):
        joints, top = [], 0.0
        for i in range(k - 1):
            lowest = BAR_HEIGHT - (k - 1 - i) * MIN_LENGTH     # leave room for the planks below
            top = rng.uniform(top + MIN_LENGTH, lowest)
            joints.append(top)
        gap = min((abs(j - p) for j in joints for p in previous_joints), default=BAR_HEIGHT)
        if gap >= MIN_JOINT_OFFSET:
            return joints
        if gap > best_gap:
            best, best_gap = joints, gap
    return best


def build_pile(planks, rng):
    # The pile is built layer by layer from the bottom. Every layer is a bit
    # narrower than the one below, so the pile gets a mound shape. The plank
    # that is laid last goes into the pile first (bottom), so the plank that is
    # laid next is always on top.
    sizes = []
    for p in reversed(planks):
        length, thickness = max(p["w"], p["h"]), min(p["w"], p["h"])   # in the pile every plank lies flat
        shrink = min(1.0, MAX_PILE_THICKNESS / thickness)              # very big planks are drawn smaller
        sizes.append((p, length * shrink, thickness * shrink))

    # size of the mound: the planks lie behind each other, so they need less area than on the floor
    area = sum(length * thickness for _, length, thickness in sizes) * PILE_FILL
    half_width = (area / PILE_SLOPE) ** 0.5
    mound_height = PILE_SLOPE * half_width
    avg_thickness = sum(t for _, _, t in sizes) / len(sizes)
    layers = max(1, min(len(sizes), round(mound_height / (avg_thickness * (1 - PILE_SINK)))))

    # number of planks per layer, proportional to the width of the layer
    widths = [1 - k / layers for k in range(layers)]
    per_layer, done = [], 0
    for k in range(layers):
        target = round(len(sizes) * sum(widths[:k + 1]) / sum(widths))
        per_layer.append(target - done)
        done = target

    heights = [0.0] * BAR_WIDTH       # top surface of the pile at every x (0 = ground)
    center = BAR_WIDTH / 2
    order = 0
    for k, count in enumerate(per_layer):
        layer_half = half_width * widths[k]
        # all planks of one layer lie behind each other on the same layer below
        below = heights[:]
        for _ in range(count):
            p, length, thickness = sizes[order]
            room = max(0.0, layer_half - length / 2)
            cx = center + rng.uniform(-room, room)
            x0, x1 = max(0, int(cx - length / 2)), min(BAR_WIDTH - 1, int(cx + length / 2))

            # the plank tilts like the pile below its two ends ...
            q = max(1, (x1 - x0) // 4)
            slope = (max(below[x1 - q:x1 + 1]) - max(below[x0:x0 + q + 1])) / max(1, x1 - x0)
            slope = max(-0.6, min(0.6, slope))
            # ... and rests on the highest point below it, sunk in a bit between the planks below
            bottom = max(below[x] - slope * (x - cx) for x in range(x0, x1 + 1)) - PILE_SINK * thickness
            bottom = max(bottom, 0.0)
            for x in range(x0, x1 + 1):
                heights[x] = max(heights[x], bottom + slope * (x - cx) + thickness)

            p["pile_x"] = cx
            p["pile_y"] = bottom + thickness / 2                  # height above the ground, made a y value below
            p["pile_angle"] = -math.degrees(math.atan(slope))     # y points down in SVG
            p["pile_size"] = (length, thickness)
            p["pile_order"] = order
            order += 1

    # if the pile is too high for the area below the bar, the whole pile is scaled down
    scale = min(1.0, (PILE_HEIGHT - 4) / max(heights))
    ground = TOTAL_HEIGHT - 3
    for p in planks:
        p["pile_x"] = center + (p["pile_x"] - center) * scale
        p["pile_y"] = ground - p["pile_y"] * scale
        p["pile_size"] = (p["pile_size"][0] * scale, p["pile_size"][1] * scale)


def svg_plank(x, y, w, h, color, extra=""):
    # one plank with a grain line along its long side
    if h >= w:
        grain = f'x1="{x + w / 2:.1f}" y1="{y + 3:.1f}" x2="{x + w / 2:.1f}" y2="{y + h - 3:.1f}"'
    else:
        grain = f'x1="{x + 3:.1f}" y1="{y + h / 2:.1f}" x2="{x + w - 3:.1f}" y2="{y + h / 2:.1f}"'
    return (
        f'<g{extra}>'
        f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{color}" '
        f'stroke="{JOINT_COLOR}" stroke-width="0.8"/>'
        f'<line {grain} stroke="rgba(60,30,0,0.35)" stroke-width="0.6"/>'
        f'</g>'
    )


def parquet_bar_html(done, total, text="", new_from=None, fall_elapsed=None):
    # done/total    = finished steps / all steps
    # new_from      = step of the last update, the planks laid since then rise in from the pile
    # fall_elapsed  = seconds since the pile appeared, while it is small the pile is still falling
    floor_parts, pile_parts = [], []
    count = laid = 0

    if total > 0:
        count = plank_count(total)
        planks = build_planks(count)
        done = max(0, min(done, total))
        laid = done * count // total                    # planks on the floor
        if new_from is None:
            new_from = done
        new_from = new_from * count // total

        # planks already laid on the floor
        for i, p in enumerate(planks[:laid]):
            extra = ' class="new"' if i >= new_from else ""
            floor_parts.append(svg_plank(p["x"], p["y"], p["w"], p["h"], p["color"], extra))

        # the remaining planks lie in the pile below the bar, drawn from the bottom up
        falling = fall_elapsed is not None and fall_elapsed < FALL_SPREAD + FALL_DURATION
        for p in sorted(planks[laid:], key=lambda q: q["pile_order"]):
            length, thickness = p["pile_size"]
            cx, cy = p["pile_x"], p["pile_y"]
            plank = svg_plank(cx - length / 2, cy - thickness / 2, length, thickness, p["color"],
                              f' transform="rotate({p["pile_angle"]:.0f} {cx:.1f} {cy:.1f})"')
            if falling:
                # bottom planks land first; a negative delay continues an animation that already started
                delay = p["pile_order"] / count * FALL_SPREAD - fall_elapsed
                plank = f'<g class="fall" style="animation-delay: {delay:.2f}s">{plank}</g>'
            pile_parts.append(plank)

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{BAR_WIDTH}" height="{TOTAL_HEIGHT}" viewBox="0 0 {BAR_WIDTH} {TOTAL_HEIGHT}">
<style>
  .new  {{ animation: lay-plank 0.4s ease-out; }}
  .fall {{ animation: fall-down {FALL_DURATION}s ease-in both; }}
  @keyframes lay-plank {{ from {{ opacity: 0; transform: translateY(16px); }} to {{ opacity: 1; transform: none; }} }}
  @keyframes fall-down {{ from {{ transform: translateY(-{TOTAL_HEIGHT + 20}px); }} to {{ transform: none; }} }}
</style>
<defs><clipPath id="floor"><rect width="{BAR_WIDTH}" height="{BAR_HEIGHT}" rx="6"/></clipPath></defs>
<rect x="0.5" y="0.5" width="{BAR_WIDTH - 1}" height="{BAR_HEIGHT - 1}" rx="6"
      fill="rgba(128,128,128,0.15)" stroke="rgba(128,128,128,0.6)" stroke-dasharray="5 3"/>
<g clip-path="url(#floor)">{"".join(floor_parts)}</g>
{"".join(pile_parts)}
</svg>"""
    # Streamlit removes inline <svg> tags, so the SVG is embedded as an image
    svg_base64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")

    percent = 100 * done / total if total else 0
    left = count - laid
    left_text = f" · {left} {'plank' if left == 1 else 'planks'} left" if total else ""
    return f"""
<div style="display: flex; justify-content: space-between; font-size: 14px; margin-bottom: 6px; opacity: 0.8;">
  <span>{text}</span><span>{percent:.0f} %{left_text}</span>
</div>
<img src="data:image/svg+xml;base64,{svg_base64}" style="width: 100%; height: auto; display: block;">
"""


STATUS_LABELS = {
    "new": "🆕 new",
    "changed": "🔄 changed on the OneDrive",
    "failed": "❌ failed",
    "parquet deleted": "🗑️ Parquet file deleted",
    "converted": "✅ converted",
    "no signals": "⚪ no wanted signals",
}


def count_todo(files):
    return len([f for f in files if f["status"] in TODO_STATUS])


def files_text(files):
    # e.g. "1 file, 1 to do" or "5 files, 2 to do"
    n = len(files)
    return f"{n} {'file' if n == 1 else 'files'}, {count_todo(files)} to do"


def file_table(files):
    rows = []
    for f in files:
        rows.append({
            "Day": f["day"],
            "Session": f["session"],
            "File": f["path"].split("/")[-1],
            "Status": STATUS_LABELS.get(f["status"], f["status"]),
            "Size (MB)": round(f["size"] / 1e6, 1),
            "Error": f.get("error") or "",
        })
    return rows


def session_table(files):
    # one row per session: how many files are done and how many still have to be converted
    rows = {}
    for f in files:
        row = rows.setdefault(f["session"], {"Day": f["day"], "Session": f["session"],
                                             "Files": 0, "Done": 0, "To do": 0, "Size (MB)": 0.0})
        row["Files"] += 1
        row["Size (MB)"] += f["size"] / 1e6
        if f["status"] in TODO_STATUS:
            row["To do"] += 1
        else:
            row["Done"] += 1
    for row in rows.values():
        row["Size (MB)"] = round(row["Size (MB)"])
    return list(rows.values())


def show_overview(placeholder, files):
    # status of all files before the download, drawn into a placeholder so it can be updated afterwards
    with placeholder.container():
        todo = count_todo(files)
        col1, col2, col3 = st.columns(3)
        col1.metric("Files on the OneDrive", len(files))
        col2.metric("Done", len(files) - todo)
        col3.metric("To do", todo)
        st.dataframe(session_table(files), hide_index=True, width="stretch")
        with st.expander("Status of all files"):
            st.dataframe(file_table(files), hide_index=True, width="stretch")


def main(converter=None):
    st.title("Lay parquet")
    st.write("Downloads the .mat files from the OneDrive and converts them to Parquet "
             f"(downsampled to one value per {ParquetConverter.samplerate} ms).")
    if converter is None:
        converter = ParquetConverter()

    if st.button("Scan OneDrive"):
        with st.spinner("Scanning the OneDrive ..."):
            st.session_state.files = converter.scan_onedrive()
            st.session_state.scan_time = time.strftime("%H:%M:%S")

    files = st.session_state.get("files")
    if not files:
        st.info("Scan the OneDrive first to see which files are already converted.")
        return
    st.caption(f"Last scan: {st.session_state.scan_time}")

    st.subheader("Status")
    overview = st.empty()
    show_overview(overview, files)

    # selection: test days -> sessions of these days, by default everything that is not converted yet
    st.subheader("Selection")
    days = sorted({f["day"] for f in files})
    files_of_day = {d: [f for f in files if f["day"] == d] for d in days}
    chosen_days = st.multiselect(
        "Test days", days,
        default=[d for d in days if count_todo(files_of_day[d])],
        format_func=lambda d: f"{d} · {files_text(files_of_day[d])}",
    )

    sessions = sorted({f["session"] for f in files if f["day"] in chosen_days})
    files_of_session = {s: [f for f in files if f["session"] == s] for s in sessions}
    chosen_sessions = st.multiselect(
        "Sessions", sessions,
        default=[s for s in sessions if count_todo(files_of_session[s])],
        format_func=lambda s: f"{s} · {files_text(files_of_session[s])}",
    )

    reconvert = st.checkbox("Also download and convert files that are already converted again")
    selected = [f for f in files if f["session"] in chosen_sessions and (reconvert or f["status"] in TODO_STATUS)]
    size_mb = sum(f["size"] for f in selected) / 1e6
    with st.expander(f"{len(selected)} {'file' if len(selected) == 1 else 'files'} selected ({size_mb:.0f} MB)"):
        st.dataframe(file_table(selected), hide_index=True, width="stretch")

    if st.button(f"Download and convert {len(selected)} files", type="primary", disabled=not selected):
        bar = st.empty()
        bar.html(parquet_bar_html(0, 0, "Starting ..."))
        last_done = 0
        pile_arrived = None       # time when the pile appeared

        def update_bar(done, total, text):
            nonlocal last_done, pile_arrived
            if pile_arrived is None and total > 0:
                pile_arrived = time.monotonic()
            fall_elapsed = time.monotonic() - pile_arrived if pile_arrived is not None else None
            bar.html(parquet_bar_html(done, total, text, new_from=last_done, fall_elapsed=fall_elapsed))
            last_done = done

        # convert_files updates the status of the selected files, they are the same entries as in 'files'
        converter.convert_files(selected, on_progress=update_bar)
        show_overview(overview, files)

        failed = [f for f in selected if f["status"] in TODO_STATUS]
        if failed:
            st.warning(f"{len(selected) - len(failed)}/{len(selected)} files done, {len(failed)} failed.")
            st.dataframe(file_table(failed), hide_index=True, width="stretch")
        else:
            st.success(f"All {len(selected)} files done.")


if __name__ == "__main__":
    main()
