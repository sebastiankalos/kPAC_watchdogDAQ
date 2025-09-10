# main.py
from pypylon import pylon
import os
import sys
import time
import datetime
import argparse
import subprocess
from PIL import Image
import numpy as np
import re

# =============================================================================
#                             CONFIGURATION (edit me)
# =============================================================================
SAVE_ROOT = r"Z:\kPAC Measurements\2025_09_10_trigtest"

# Acquisition
NUM_IMAGES_DEFAULT = 10        # default per camera if not overridden by ShotsToTake
USE_TRIGGER = True            # True -> hardware trigger, False -> freerun
PROMPT_ON_OVERWRITE = True    # if output exists: ask before deleting (No -> abort). If False, then images are simply added to the existing folder without warning
VERBOSE_ERRORS = True         # print grab/save errors

# Watchdog / display
REFRESH_INTERVAL = 0.2        # seconds between refreshes
INACTIVITY_TIMEOUT = 15.0     # stop viewer if no new images for N seconds (0 = never stop)

# Global display scaling (used when a camera has no individual limits)
# Choose one auto mode, or set VMIN & VMAX to force a global manual window.
DISPLAY_AUTO_MODE = "minmax"  # "minmax" | "dtype" | "pct"
ASSUME_BITS = 12              # used only when DISPLAY_AUTO_MODE=="dtype" (8/10/12/16). None to infer
VMIN = None                   # manual lower bound (overrides auto when paired with VMAX)
VMAX = None                   # manual upper bound (overrides auto when paired with VMIN)
PCT_LOW = 1.0                 # for DISPLAY_AUTO_MODE=="pct"
PCT_HIGH = 99.0

# Per-camera display limits (optional). Any camera not listed, or with None values,
# will use the global manual VMIN/VMAX (if both set), else the global auto mode.
DISPLAY_LIMITS = {
    # "Interferometry1": {"vmin": 200, "vmax": 2200},
    # "Interferometry2": {"vmin": 150, "vmax": 2000},
     "FluoresCam":      {"vmin": 0, "vmax": 2**12-1},
}

# Cameras (enable/disable by flipping 'Enabled')
CAMERA_CONFIGS = [
    {
        "Name": "Interferometry1",
        "SerialNumber": "21777901",
        "Settings": {
            "Enabled": True,
            "Gain": 0,
            "ExposureTime": 1000, #microseconds
            "PixelFormat": "Mono12",
            "Height": 1026,
            "Width": 1282,
            "TriggerSource": "Line1",
            # "ShotsToTake": 10,
        },
    },
    {
        "Name": "Interferometry2",
        "SerialNumber": "24498305",
        "Settings": {
            "Enabled": True,
            "Gain": 0,
            "ExposureTime": 1000, #microseconds
            "PixelFormat": "Mono12",
            "Height": 1026,
            "Width": 1282,
            "TriggerSource": "Line1",
        },
    },
    {
        "Name": "FluoresCam",
        "SerialNumber": "24552367",
        "Settings": {
            "Enabled": False,
            "Gain": 0,
            "ExposureTime": 1000, #microseconds
            "PixelFormat": "Mono12",
            "Height": 886,
            "Width": 1296,
            "Offset X": 200,
            "Offset Y": 298,
            "TriggerSource": "Line1",
        },
    },
    {
        "Name": "ExitMode",
        "SerialNumber": "24552377",
        "Settings": {
            "Enabled": False,
            "Gain": 0,
            "ExposureTime": 1000, #microseconds
            "PixelFormat": "Mono8",
            "Height": 1216,
            "Width": 1936,
            "Offset X": 0,
            "Offset Y": 0,
            "TriggerSource": "Line1",
        },
    },
]

# =============================================================================
#                              UTILITIES
# =============================================================================

def _human_timestamp_now():
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]

def _set_node(cam, node_name, value):
    try:
        getattr(cam, node_name).SetValue(value)
        return True
    except Exception:
        return False

def _get_node(cam, node_name):
    try:
        return getattr(cam, node_name).GetValue()
    except Exception:
        return None

def ensure_output_dirs(cam_cfgs, save_root, prompt=True):
    """
    Create save_root and per-camera folders.
    If directory exists and user declines overwrite -> ABORT program.
    """
    if os.path.exists(save_root):
        if prompt:
            print(f"WARNING: The output directory already exists:\n  {save_root}")
            try:
                resp = input("Delete it and all its contents? [y/N]: ").strip().lower()
            except EOFError:
                resp = ""
            if resp in ("y", "yes"):
                import shutil
                print(f"Overwriting contents of {save_root}...")
                shutil.rmtree(save_root)
                os.makedirs(save_root)
            else:
                print("User declined overwrite. Aborting.")
                sys.exit(1)
    else:
        os.makedirs(save_root)

    camera_dirs = []
    for cam in cam_cfgs:
        if cam.get("Settings", {}).get("Enabled", True):
            d = os.path.join(save_root, cam["Name"])
            os.makedirs(d, exist_ok=True)
            camera_dirs.append(d)
    return camera_dirs

def _write_camera_settings_file(save_dir, name, serial, user_settings, cam):
    """
    Writes 'camera_settings.txt' into the camera's folder with:
      - timestamp
      - device info (model, serial, transport)
      - user-requested settings
      - actual applied values read back from the camera
      - viewer display limits used for this camera
    """
    path = os.path.join(save_dir, "camera_settings.txt")
    try:
        model = cam.GetDeviceInfo().GetModelName()
    except Exception:
        model = "Unknown"

    # actual values (best-effort)
    actual = {
        "AcquisitionMode": _get_node(cam, "AcquisitionMode"),
        "TriggerSelector": _get_node(cam, "TriggerSelector"),
        "TriggerMode": _get_node(cam, "TriggerMode"),
        "TriggerSource": _get_node(cam, "TriggerSource"),
        "PixelFormat": _get_node(cam, "PixelFormat"),
        "Width": _get_node(cam, "Width"),
        "Height": _get_node(cam, "Height"),
        "OffsetX": _get_node(cam, "OffsetX"),
        "OffsetY": _get_node(cam, "OffsetY"),
        "Gain": _get_node(cam, "Gain"),
        "ExposureTime": _get_node(cam, "ExposureTime"),
        "GevSCPSPacketSize": _get_node(cam, "GevSCPSPacketSize"),
        "GevSCPD": _get_node(cam, "GevSCPD"),
    }

    cam_limits = DISPLAY_LIMITS.get(name, {})
    vmin_local = cam_limits.get("vmin")
    vmax_local = cam_limits.get("vmax")
    if vmin_local is None or vmax_local is None:
        # fall back to global if both set, else note the auto mode
        viewer_limits = {"mode": DISPLAY_AUTO_MODE}
        if VMIN is not None and VMAX is not None:
            viewer_limits = {"vmin": VMIN, "vmax": VMAX}
        else:
            if DISPLAY_AUTO_MODE == "dtype":
                viewer_limits["assume_bits"] = ASSUME_BITS
            elif DISPLAY_AUTO_MODE == "pct":
                viewer_limits["pmin"] = PCT_LOW
                viewer_limits["pmax"] = PCT_HIGH
    else:
        viewer_limits = {"vmin": vmin_local, "vmax": vmax_local}

    lines = []
    lines.append(f"Camera settings dump for '{name}'")
    lines.append(f"Timestamp: {datetime.datetime.now().isoformat(timespec='milliseconds')}")
    lines.append("")
    lines.append("Device:")
    lines.append(f"  Model:  {model}")
    lines.append(f"  Serial: {serial}")
    lines.append("")
    lines.append("User requested settings:")
    for k, v in user_settings.items():
        lines.append(f"  {k}: {v}")
    lines.append("")
    lines.append("Applied (read back):")
    for k, v in actual.items():
        lines.append(f"  {k}: {v}")
    lines.append("")
    lines.append("Viewer display limits for this camera:")
    if "vmin" in viewer_limits and "vmax" in viewer_limits:
        lines.append(f"  vmin: {viewer_limits['vmin']}")
        lines.append(f"  vmax: {viewer_limits['vmax']}")
    else:
        lines.append(f"  mode: {viewer_limits.get('mode', 'minmax')}")
        if viewer_limits.get("mode") == "dtype":
            lines.append(f"  assume_bits: {viewer_limits.get('assume_bits')}")
        if viewer_limits.get("mode") == "pct":
            lines.append(f"  pmin: {viewer_limits.get('pmin')}")
            lines.append(f"  pmax: {viewer_limits.get('pmax')}")

    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))

# =============================================================================
#                           ACQUISITION (DAQ)
# =============================================================================

def configure_camera(cam, settings):
    cam.Open()
    cam.AcquisitionMode.SetValue("Continuous")

    if USE_TRIGGER:
        trigger_source = settings.get("TriggerSource", "Line1")
        cam.TriggerSelector.SetValue("FrameStart")
        cam.TriggerMode.SetValue("On")
        cam.TriggerSource.SetValue(trigger_source)
        print(f"{cam.GetDeviceInfo().GetModelName()} SN {cam.GetDeviceInfo().GetSerialNumber()}: Triggered on {trigger_source}")
    else:
        cam.TriggerMode.SetValue("Off")
        print(f"{cam.GetDeviceInfo().GetModelName()} SN {cam.GetDeviceInfo().GetSerialNumber()}: Freerun")

    # Buffers for bursts
    try:
        cam.MaxNumBuffer = 50
    except Exception:
        pass

    # Parameter setting
    params = {
        "ExposureTime": settings.get("ExposureTime"),
        "Gain": settings.get("Gain"),
        "Width": settings.get("Width"),
        "Height": settings.get("Height"),
        "PixelFormat": settings.get("PixelFormat"),
    }
    for node, value in params.items():
        if value is not None:
            _set_node(cam, node, value)

    # Offsets (both spellings)
    for k_src, node in [("Offset X", "OffsetX"), ("Offset Y", "OffsetY"),
                        ("OffsetX", "OffsetX"), ("OffsetY", "OffsetY")]:
        if k_src in settings:
            _set_node(cam, node, settings[k_src])

    # Gentle GigE tuning (ignored if not supported)
    try:
        max_ps = cam.GevSCPSPacketSize.GetMax()
        want = 9000 if max_ps >= 9000 else max_ps
        cam.GevSCPSPacketSize.SetValue(want)
    except Exception:
        pass
    try:
        cam.GevSCPD.SetValue(min(getattr(cam.GevSCPD, "GetMax", lambda: 10000)(), 2000))
    except Exception:
        pass

def _decide_output_bit_depth(cam):
    """Return (out_bits, pylon_pixel_type) based on *actual* PixelFormat."""
    try:
        pf = cam.PixelFormat.GetValue()
    except Exception:
        return 16, pylon.PixelType_Mono16
    pf_l = str(pf).lower()
    if pf_l.startswith("mono8"):
        return 8, pylon.PixelType_Mono8
    return 16, pylon.PixelType_Mono16  # Mono10/12/12p/16 -> save as 16-bit

def build_cameras(enabled_configs, save_root):
    """Return list of (name, cam, save_dir, converter, out_bits, waitobj, expected_shape)."""
    factory = pylon.TlFactory.GetInstance()
    devices = factory.EnumerateDevices()
    dev_by_sn = {d.GetSerialNumber(): d for d in devices}

    cams = []
    for cfg in enabled_configs:
        name = cfg["Name"]
        serial = cfg["SerialNumber"]
        settings = cfg["Settings"]

        if not settings.get("Enabled", True):
            continue

        dev = dev_by_sn.get(serial)
        if not dev:
            print(f"Camera '{name}' (SN: {serial}) not found.")
            continue

        save_dir = os.path.join(save_root, name)
        os.makedirs(save_dir, exist_ok=True)

        cam = pylon.InstantCamera(factory.CreateDevice(dev))
        configure_camera(cam, settings)

        out_bits, px_type = _decide_output_bit_depth(cam)
        converter = pylon.ImageFormatConverter()
        converter.OutputPixelFormat = px_type
        converter.OutputBitAlignment = pylon.OutputBitAlignment_MsbAligned

        waitobj = None
        try:
            waitobj = cam.GetGrabResultWaitObject()
        except Exception:
            pass

        # Read back actual width/height after applying settings
        try:
            exp_w = int(cam.Width.GetValue())
            exp_h = int(cam.Height.GetValue())
            expected_shape = (exp_h, exp_w)
        except Exception:
            expected_shape = None

        # Write camera_settings.txt into the folder (requested)
        _write_camera_settings_file(save_dir, name, serial, settings, cam)

        cams.append((name, cam, save_dir, converter, out_bits, waitobj, expected_shape))
    return cams

def _validate_frame(img_array, expected_shape, out_bits):
    """
    Basic sanity checks. Return (ok: bool, reason: str or None).
    - Shape must match expected (if known)
    - Image not constant (all pixels same)
    """
    if img_array is None:
        return False, "no_data"
    if expected_shape and (img_array.shape[:2] != expected_shape):
        return False, f"shape_mismatch_got{img_array.shape[:2]}_exp{expected_shape}"
    if img_array.size > 0:
        vmin = int(np.min(img_array))
        vmax = int(np.max(img_array))
        if vmin == vmax:
            return False, f"constant_{vmin}"
    return True, None

def save_frame(image_array, save_dir, cam_name, idx, out_bits, fail_reason=None):
    """Save TIFF. If fail_reason is not None, add '_FAIL' to the filename."""
    ts_str = _human_timestamp_now()
    mid = f"{cam_name}_shot_{ts_str}_n{idx:03d}"
    if fail_reason:
        mid += "_FAIL"
    filename = f"{mid}.tiff"
    path = os.path.join(save_dir, filename)
    try:
        if out_bits == 8:
            if image_array.dtype != np.uint8:
                image_array = image_array.astype(np.uint8, copy=False)
        else:
            if image_array.dtype != np.uint16:
                image_array = image_array.astype(np.uint16, copy=False)
        Image.fromarray(image_array).save(path)
        if fail_reason:
            print(f"[WARN] {cam_name}: Saved (FLAGGED) {filename} ({out_bits}-bit) reason={fail_reason}")
        else:
            print(f"{cam_name}: Saved {filename} ({out_bits}-bit)")
        return True, path
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

def acquire_images_event_driven(camera_configs, save_root):
    """Event-driven acquisition with wait-before-retrieve + error summary + FAIL tagging."""
    enabled_cfgs = [c for c in camera_configs if c.get("Settings", {}).get("Enabled", True)]
    cam_tuples = build_cameras(enabled_cfgs, save_root)
    if not cam_tuples:
        print("No cameras available.")
        return

    # Per-camera targets/counters/stats
    targets, counters, stats = {}, {}, {}
    cfg_by_name = {cfg["Name"]: cfg for cfg in enabled_cfgs}
    for name, cam, _, _, _, _, _ in cam_tuples:
        shots = cfg_by_name[name]["Settings"].get("ShotsToTake", NUM_IMAGES_DEFAULT)
        targets[name] = int(shots)
        counters[name] = 0
        stats[name] = {"saved": 0, "grab_failed": 0, "invalid_results": 0, "save_errors": 0, "flagged_fail": 0}

    try:
        for _, cam, _, _, _, _, _ in cam_tuples:
            cam.StartGrabbing()

        print("Acquiring (event-driven)… cameras may receive different numbers of triggers.")
        remaining_total = sum(targets.values())

        while remaining_total > 0:
            any_progress = False
            for name, cam, save_dir, converter, out_bits, waitobj, expected_shape in cam_tuples:
                if counters[name] >= targets[name]:
                    continue

                # Wait a few ms for readiness; if not ready, skip this camera this pass
                ready = True
                if waitobj is not None:
                    try:
                        ready = bool(waitobj.Wait(5))  # ms
                    except Exception:
                        ready = False
                if not ready:
                    continue

                grab = cam.RetrieveResult(0, pylon.TimeoutHandling_Return)
                if grab is None:
                    stats[name]["invalid_results"] += 1
                    continue

                try:
                    is_valid = getattr(grab, "IsValid", lambda: False)()
                    if not is_valid:
                        stats[name]["invalid_results"] += 1
                        continue

                    if not grab.GrabSucceeded():
                        stats[name]["grab_failed"] += 1
                        if VERBOSE_ERRORS:
                            try:
                                code = grab.GetErrorCode()
                                desc = grab.GetErrorDescription()
                            except Exception:
                                code, desc = "?", "?"
                            print(f"[WARN] {name}: Grab failed [{code}] {desc}")
                        continue

                    image = converter.Convert(grab)
                    img_array = image.GetArray()
                    if out_bits == 8 and img_array.dtype != np.uint8:
                        img_array = img_array.astype(np.uint8, copy=False)
                    elif out_bits == 16 and img_array.dtype != np.uint16:
                        img_array = img_array.astype(np.uint16, copy=False)

                    ok, reason = _validate_frame(img_array, expected_shape, out_bits)

                    counters[name] += 1
                    idx = counters[name]
                    ok_save, path_or_err = save_frame(
                        img_array, save_dir, name, idx, out_bits,
                        fail_reason=(None if ok else reason)
                    )
                    if ok_save:
                        stats[name]["saved"] += 1
                        if not ok:
                            stats[name]["flagged_fail"] += 1
                        remaining_total -= 1
                        any_progress = True
                    else:
                        stats[name]["save_errors"] += 1
                        if VERBOSE_ERRORS:
                            print(f"[ERROR] {name}: Save failed for n={idx}: {path_or_err}")
                finally:
                    try:
                        if getattr(grab, "IsValid", lambda: False)():
                            grab.Release()
                    except Exception:
                        pass

            if not any_progress:
                time.sleep(0.001)

        print("All targets reached for all enabled cameras.")

    finally:
        for _, cam, _, _, _, _, _ in cam_tuples:
            try:
                if cam.IsGrabbing():
                    cam.StopGrabbing()
            except Exception:
                pass
            try:
                cam.Close()
            except Exception:
                pass

        print("\n=== Acquisition Summary ===")
        for name in stats:
            t = targets[name]
            s = stats[name]
            print(
                f"{name}: requested={t}, saved={s['saved']}, "
                f"grab_failed={s['grab_failed']}, invalid_results={s['invalid_results']}, "
                f"save_errors={s['save_errors']}, flagged_FAIL={s['flagged_fail']}"
            )

# =============================================================================
#                           WATCHDOG (separate process)
# =============================================================================

def _init_matplotlib():
    import matplotlib
    try:
        matplotlib.use("TkAgg")
    except Exception:
        pass
    return matplotlib

def _dtype_max(arr, assume_bits=None):
    if assume_bits in (8, 10, 12, 16):
        return (1 << assume_bits) - 1
    if np.issubdtype(arr.dtype, np.integer):
        return np.iinfo(arr.dtype).max
    return float(np.nanmax(arr))

def _scale_for_display(arr, mode="minmax", vmin=None, vmax=None, pmin=1.0, pmax=99.0, assume_bits=None):
    if arr is None:
        return None
    arr = np.asarray(arr)
    if arr.ndim > 2:
        arr = arr.squeeze()

    if vmin is not None and vmax is not None and vmax > vmin:
        lo, hi = vmin, vmax
    else:
        m = (mode or "minmax").lower()
        if m == "dtype":
            lo, hi = 0, _dtype_max(arr, assume_bits)
        elif m == "pct":
            lo, hi = np.percentile(arr, [pmin, pmax])
            if not np.isfinite(lo) or not np.isfinite(hi) or hi <= lo:
                lo, hi = float(np.nanmin(arr)), float(np.nanmax(arr))
        else:
            lo, hi = float(np.nanmin(arr)), float(np.nanmax(arr))

    arrc = np.clip(arr.astype(np.float64, copy=False), lo, hi)
    if hi == lo:
        return np.zeros_like(arrc, dtype=np.uint8)
    return ((arrc - lo) / (hi - lo) * 255.0).round().astype(np.uint8)

VALID_EXTS = (".tif", ".tiff")

def _latest_image_path(folder):
    try:
        images = [f for f in os.listdir(folder) if f.lower().endswith(VALID_EXTS)]
    except FileNotFoundError:
        return None
    if not images:
        return None
    latest = max(images, key=lambda f: os.path.getmtime(os.path.join(folder, f)))
    return os.path.join(folder, latest)

def _count_images(folder):
    try:
        return sum(f.lower().endswith(VALID_EXTS) for f in os.listdir(folder))
    except Exception:
        return 0

# Parse our filename format to get timestamp + n### + FAIL
_FNAME_RE = re.compile(
    r"""^(?P<cam>.+?)_shot_(?P<ts>\d{8}_\d{6}_\d{3})_n(?P<n>\d{3})(?P<fail>_FAIL)?\.tiff$""",
    re.IGNORECASE
)

def _viewer_loop(folders, refresh, idle_timeout, auto_mode, vmin_g, vmax_g, pmin, pmax, assume_bits):
    _init_matplotlib()
    import matplotlib.pyplot as plt
    from matplotlib import gridspec
    from datetime import datetime as _dt

    plt.ion()
    fig = plt.figure(figsize=(12, 6))
    try:
        fig.canvas.manager.set_window_title("Watchdog Viewer")
    except Exception:
        pass

    refresh_counter = 0
    last_seen = {}
    last_change_time = time.time()

    while True:
        refresh_counter += 1
        now = time.time()
        fig.clf()

        images8, titles, counts, uniq_folders, latest_paths = [], [], [], [], []
        seen = set()
        for folder in folders:
            real = os.path.abspath(folder)
            cam_name = os.path.basename(real)  # folder == camera name
            if real in seen:
                continue
            seen.add(real)
            uniq_folders.append(real)

            path = _latest_image_path(real)
            total = _count_images(real)
            counts.append(total)
            latest_paths.append(path)

            if path:
                try:
                    with Image.open(path) as img:
                        arr = np.array(img)

                    # Choose per-camera limits if available; else global manual; else auto
                    cam_limits = DISPLAY_LIMITS.get(cam_name, {})
                    vmin_local = cam_limits.get("vmin")
                    vmax_local = cam_limits.get("vmax")

                    if vmin_local is not None and vmax_local is not None:
                        disp = _scale_for_display(arr, "minmax", vmin=vmin_local, vmax=vmax_local,
                                                  pmin=pmin, pmax=pmax, assume_bits=assume_bits)
                    elif vmin_g is not None and vmax_g is not None:
                        disp = _scale_for_display(arr, "minmax", vmin=vmin_g, vmax=vmax_g,
                                                  pmin=pmin, pmax=pmax, assume_bits=assume_bits)
                    else:
                        disp = _scale_for_display(arr, auto_mode, vmin=None, vmax=None,
                                                  pmin=pmin, pmax=pmax, assume_bits=assume_bits)

                    # Short, clean labeling
                    fname = os.path.basename(path)
                    m = _FNAME_RE.match(fname)
                    ts_str = ""
                    n_str = ""
                    fail = False
                    if m:
                        ts_str = m.group("ts")
                        n_str = f"n{m.group('n')}"
                        fail = bool(m.group("fail"))
                    else:
                        # fallback: show filename if pattern doesn’t match
                        ts_str = fname
                        n_str = ""

                    images8.append(disp)
                    titles.append((cam_name, ts_str, n_str, fail, total))
                except Exception as e:
                    print(f"Error loading image from {real}: {e}")
                    images8.append(None)
                    titles.append((cam_name, "<error>", "", False, total))
            else:
                images8.append(None)
                titles.append((cam_name, "<no image>", "", False, total))

        # Change detection for inactivity
        changed = False
        for i, folder in enumerate(uniq_folders):
            cur = (latest_paths[i], counts[i])
            if last_seen.get(folder) != cur:
                last_seen[folder] = cur
                changed = True
        if changed:
            last_change_time = now

        idle_for = now - last_change_time
        stop_due_to_inactivity = (idle_timeout > 0 and idle_for >= idle_timeout)

        # Title
        now_str = _dt.now().strftime("%H:%M:%S")
        blink = "●" if (refresh_counter % 2) else "○"
        extra = f" | idle {int(idle_for)}s / {int(idle_timeout)}s" if idle_timeout > 0 else ""
        fig.suptitle(f"Watchdog #{refresh_counter}  {now_str}  {blink}{extra}", fontsize=10)

        # Plot
        n = len(images8)
        if n > 0:
            cols = min(3, n)
            rows = (n + cols - 1) // cols
            spec = gridspec.GridSpec(rows, cols, figure=fig)
            for i in range(n):
                ax = fig.add_subplot(spec[i])
                img = images8[i]
                cam_name, ts_str, n_str, fail, total = titles[i]

                if img is not None:
                    ax.imshow(img, cmap="gray", vmin=0, vmax=255)
                else:
                    ax.text(0.5, 0.5, "No image", ha="center", va="center", fontsize=12)
                    ax.set_facecolor("0.1")

                # Clean title: just the camera name
                ax.set_title(cam_name, fontsize=11, pad=2)
                ax.axis("off")

                # Top-left overlay: timestamp (line 1), image number (line 2)
                overlay = ts_str
                if n_str:
                    overlay += f"\n{n_str}"
                ax.text(
                    0.01, 0.99, overlay,
                    transform=ax.transAxes, ha="left", va="top", color="w", fontsize=9,
                    bbox=dict(facecolor="black", alpha=0.5, boxstyle="round,pad=0.2")
                )

                # Top-right: total count; plus red FAIL tag if flagged
                right_txt = f"total: {total}"
                face = "black"
                if fail:
                    right_txt = "FAIL\n" + right_txt
                    face = "red"
                ax.text(
                    0.99, 0.99, right_txt,
                    transform=ax.transAxes, ha="right", va="top", color="w", fontsize=9,
                    bbox=dict(facecolor=face, alpha=0.6, boxstyle="round,pad=0.2")
                )

        fig.tight_layout(rect=[0, 0, 1, 0.95])
        fig.canvas.draw()
        fig.canvas.flush_events()
        time.sleep(refresh)

        if stop_due_to_inactivity:
            print(f"Inactivity timeout reached: no new images for {int(idle_for)} seconds. Stopping monitor.")
            break

    plt.ioff()
    plt.show()

def _watchdog_worker_cli():
    """Worker entrypoint: run the viewer in THIS process (its main thread)."""
    if "--watchdog-worker" in sys.argv:
        sys.argv.remove("--watchdog-worker")
    p = argparse.ArgumentParser(description="Watchdog worker process (GUI runs in main thread).")
    p.add_argument("--refresh", type=float, required=True)
    p.add_argument("--idle", type=float, required=True)
    p.add_argument("folders", nargs="+")
    args = p.parse_args()

    _viewer_loop(
        folders=args.folders,
        refresh=args.refresh,
        idle_timeout=args.idle,
        auto_mode=DISPLAY_AUTO_MODE,
        vmin_g=VMIN, vmax_g=VMAX,
        pmin=PCT_LOW, pmax=PCT_HIGH,
        assume_bits=ASSUME_BITS,
    )

def launch_watchdog_process(folders):
    """Launch the GUI viewer in a separate Python process (safe for Tk)."""
    cmd = [
        sys.executable, __file__, "--watchdog-worker",
        "--refresh", str(REFRESH_INTERVAL),
        "--idle", str(INACTIVITY_TIMEOUT),
    ]
    cmd += list(folders)
    subprocess.Popen(cmd, close_fds=(os.name != "nt"))

# =============================================================================
#                                  MAIN
# =============================================================================

def main():
    # Prepare output & per-camera dirs (with optional prompt; abort if declined)
    camera_dirs = ensure_output_dirs(CAMERA_CONFIGS, SAVE_ROOT, prompt=PROMPT_ON_OVERWRITE)
    # Start viewer as a separate process (Tk main thread lives in that process)
    launch_watchdog_process(camera_dirs)
    # Run acquisition (blocks until all requested images saved)
    acquire_images_event_driven(CAMERA_CONFIGS, SAVE_ROOT)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Combined DAQ + Watchdog")
    ap.add_argument("--list", action="store_true", help="List connected cameras and exit")
    ap.add_argument("--watchdog-worker", action="store_true", help=argparse.SUPPRESS)
    args, _unknown = ap.parse_known_args()

    if args.watchdog_worker:
        if "--watchdog-worker" in sys.argv:
            sys.argv.remove("--watchdog-worker")
        _watchdog_worker_cli()
        sys.exit(0)

    if args.list:
        factory = pylon.TlFactory.GetInstance()
        devices = factory.EnumerateDevices()
        for i, d in enumerate(devices):
            print(f"[{i}] {d.GetModelName()} - SN: {d.GetSerialNumber()}")
        sys.exit(0)

    main()
