from pypylon import pylon
import os
import sys
import time
import datetime
import argparse
import subprocess
import threading
from PIL import Image
import numpy as np

# ====== Configuration ======
SAVE_ROOT = r"C:\Users\ladmin\Documents\kPAC_watchdogDAQ_test"
num_images = 15                 # Default shots per camera (used if a camera lacks Settings['ShotsToTake'])
use_trigger = True             # True to enable triggered acquisition
OVERWRITE_EXISTING = True      # If True and SAVE_ROOT exists, ask user to confirm before deleting
VERBOSE_ERRORS = True          # Print grab/save errors as they happen

camera_configs = [
    {
        'Name': 'Interferometry1',
        'SerialNumber': '21777901',
        'Settings': {
            'Enabled': True,
            'Gain': 0,
            'ExposureTime': 1000,   # microseconds
            'PixelFormat': 'Mono12',
            'Height': 1026,
            'Width': 1282,
            'TriggerSource': 'Line1',
            # 'ShotsToTake': 10,
        }
    },
    {
        'Name': 'Interferometry2',
        'SerialNumber': '24498305',
        'Settings': {
            'Enabled': True,
            'Gain': 0,
            'ExposureTime': 1000,
            'PixelFormat': 'Mono12',
            'Height': 1026,
            'Width': 1282,
            'TriggerSource': 'Line1',
            # 'ShotsToTake': 10,
        }
    },
    {
        'Name': 'FluoresCam',
        'SerialNumber': '24552367',
        'Settings': {
            'Enabled': False,
            'Gain': 0,
            'ExposureTime': 1000,
            'PixelFormat': 'Mono12',
            'Height': 886,
            'Width': 1296,
            'Offset X': 200,
            'Offset Y': 298,
            'TriggerSource': 'Line1',
            # 'ShotsToTake': 5,
        }
    },
    {
        'Name': 'ExitMode',
        'SerialNumber': '24552377',
        'Settings': {
            'Enabled': False,             # toggle True/False to activate/deactivate
            'Gain': 0,
            'ExposureTime': 1000,
            'PixelFormat': 'Mono8',
            'Height': 1216,
            'Width': 1936,
            'Offset X': 0,
            'Offset Y': 0,
            'TriggerSource': 'Line1',
            # 'ShotsToTake': 5,
        }
    },
]

# ====== Helpers ======
def _human_timestamp_now():
    """PC wall-clock, 'YYYYMMDD_HHMMSS_mmm'."""
    return datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]

def ensure_base_and_cam_dirs(cam_cfgs):
    """
    Create SAVE_ROOT and all enabled camera subfolders; return list of folders.
    If SAVE_ROOT exists and OVERWRITE_EXISTING is True, ask for confirmation.
    """
    overwrite = False
    if os.path.exists(SAVE_ROOT):
        if OVERWRITE_EXISTING:
            print(f"WARNING: The output directory already exists:\n  {SAVE_ROOT}")
            try:
                resp = input("Delete it and all its contents? [y/N]: ").strip().lower()
            except EOFError:
                resp = ""
            if resp in ("y", "yes"):
                overwrite = True
            else:
                print("Overwrite cancelled; appending to existing folder.")
        else:
            print(f"Appending to existing folder {SAVE_ROOT}")
    else:
        os.makedirs(SAVE_ROOT)

    if overwrite:
        import shutil
        print(f"Overwriting contents of {SAVE_ROOT}...")
        shutil.rmtree(SAVE_ROOT)
        os.makedirs(SAVE_ROOT)

    camera_dirs = []
    for cam in cam_cfgs:
        if cam.get('Settings', {}).get('Enabled', True):
            d = os.path.join(SAVE_ROOT, cam['Name'])
            os.makedirs(d, exist_ok=True)
            camera_dirs.append(d)
    return camera_dirs

def launch_watchdog_viewer(folders, refresh=1.0):
    """Start the watchdog GUI after ensuring folders exist."""
    for f in folders:
        os.makedirs(f, exist_ok=True)
    cmd = [sys.executable, "watchdog.py", *folders, "--refresh", str(refresh)]
    subprocess.Popen(cmd)

def _set_node(cam, node_name, value):
    """Safely set a GenICam node if present."""
    try:
        getattr(cam, node_name).SetValue(value)
        return True
    except Exception:
        return False

def configure_camera(cam, settings):
    cam.Open()
    cam.AcquisitionMode.SetValue("Continuous")

    if use_trigger:
        trigger_source = settings.get('TriggerSource', 'Line1')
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

    # Best-effort parameter setting
    params = {
        "ExposureTime": settings.get('ExposureTime'),
        "Gain": settings.get('Gain'),
        "Width": settings.get('Width'),
        "Height": settings.get('Height'),
        "PixelFormat": settings.get('PixelFormat'),
    }
    for node, value in params.items():
        if value is not None:
            _set_node(cam, node, value)

    # Handle offsets with either key spelling
    for k_src, node in [('Offset X', 'OffsetX'), ('Offset Y', 'OffsetY'),
                        ('OffsetX', 'OffsetX'), ('OffsetY', 'OffsetY')]:
        if k_src in settings:
            _set_node(cam, node, settings[k_src])

    # --- Gentle GigE tuning (ignored if not supported) ---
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
    """
    Read camera's *actual* PixelFormat and decide output bit depth & converter pixel type.
    - Mono8  -> save 8-bit TIFF
    - Mono10/12/12p/16 -> save 16-bit TIFF (MSB-aligned)
    Returns (out_bits, pylon_pixel_type)
    """
    try:
        pf = cam.PixelFormat.GetValue()
    except Exception:
        return 16, pylon.PixelType_Mono16  # safe default

    pf_l = str(pf).lower()
    if pf_l.startswith("mono8"):
        return 8, pylon.PixelType_Mono8
    return 16, pylon.PixelType_Mono16

def build_cameras(enabled_configs):
    """Create, configure, and return a list of (name, cam, save_dir, converter, out_bits, waitobj)."""
    factory = pylon.TlFactory.GetInstance()
    devices = factory.EnumerateDevices()
    dev_by_sn = {d.GetSerialNumber(): d for d in devices}

    cams = []
    for cfg in enabled_configs:
        name = cfg['Name']
        serial = cfg['SerialNumber']
        settings = cfg['Settings']

        if not settings.get('Enabled', True):
            continue

        dev = dev_by_sn.get(serial)
        if not dev:
            print(f"Camera '{name}' (SN: {serial}) not found.")
            continue

        save_dir = os.path.join(SAVE_ROOT, name)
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

        cams.append((name, cam, save_dir, converter, out_bits, waitobj))
    return cams

def save_frame(image_array, save_dir, cam_name, idx, out_bits):
    """
    Save TIFF with per-camera index and classic 'shot_YYYYMMDD_HHMMSS_mmm' label (PC time).
    - out_bits = 8  -> expects uint8 array, saves 8-bit TIFF
    - out_bits = 16 -> expects uint16 array (12-bit data preserved), saves 16-bit TIFF
    Returns (ok: bool, path_or_err: str)
    """
    ts_str = _human_timestamp_now()
    filename = f"{cam_name}_shot_{ts_str}_n{idx:03d}.tiff"
    path = os.path.join(save_dir, filename)

    try:
        if out_bits == 8:
            if image_array.dtype != np.uint8:
                image_array = image_array.astype(np.uint8, copy=False)
        else:
            if image_array.dtype != np.uint16:
                image_array = image_array.astype(np.uint16, copy=False)

        Image.fromarray(image_array).save(path)
        print(f"{cam_name}: Saved {filename} ({out_bits}-bit)")
        return True, path
    except Exception as e:
        return False, f"{type(e).__name__}: {e}"

def acquire_images_event_driven(camera_configs):
    """
    Event-driven acquisition with readiness wait + error reporting:
    - WaitObject.Wait() before RetrieveResult() -> far fewer 'invalid_results'.
    - Logs grab failures and save errors; prints per-camera summary at the end.
    """
    enabled_cfgs = [c for c in camera_configs if c.get('Settings', {}).get('Enabled', True)]
    cam_tuples = build_cameras(enabled_cfgs)
    if not cam_tuples:
        print("No cameras available.")
        return

    # Per-camera targets, counters, error stats
    targets, counters, stats = {}, {}, {}
    cfg_by_name = {cfg['Name']: cfg for cfg in enabled_cfgs}
    for name, cam, _, _, _, _ in cam_tuples:
        shots = cfg_by_name[name]['Settings'].get('ShotsToTake', num_images)
        targets[name] = int(shots)
        counters[name] = 0
        stats[name] = {"saved": 0, "grab_failed": 0, "invalid_results": 0, "save_errors": 0}

    try:
        # Start all cameras
        for _, cam, _, _, _, _ in cam_tuples:
            cam.StartGrabbing()

        print("Acquiring (event-driven)… cameras may receive different numbers of triggers.")
        remaining_total = sum(targets.values())

        while remaining_total > 0:
            any_progress = False

            for name, cam, save_dir, converter, out_bits, waitobj in cam_tuples:
                if counters[name] >= targets[name]:
                    continue  # this camera already done

                # Wait briefly for readiness (5 ms). If not ready, skip to next camera.
                ready = True
                if waitobj is not None:
                    try:
                        ready = bool(waitobj.Wait(5))
                    except Exception:
                        ready = False
                if not ready:
                    continue

                # Retrieve without further timeout; the wait above should guarantee data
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

                    # Convert to target bit depth
                    image = converter.Convert(grab)
                    img_array = image.GetArray()
                    if out_bits == 8 and img_array.dtype != np.uint8:
                        img_array = img_array.astype(np.uint8, copy=False)
                    elif out_bits == 16 and img_array.dtype != np.uint16:
                        img_array = img_array.astype(np.uint16, copy=False)

                    counters[name] += 1
                    idx = counters[name]

                    ok, path_or_err = save_frame(img_array, save_dir, name, idx, out_bits)
                    if ok:
                        stats[name]["saved"] += 1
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
                # Brief sleep to avoid spinning when nothing is ready
                time.sleep(0.001)

        print("All targets reached for all enabled cameras.")

    finally:
        # Clean shutdown
        for _, cam, _, _, _, _ in cam_tuples:
            try:
                if cam.IsGrabbing():
                    cam.StopGrabbing()
            except Exception:
                pass
            try:
                cam.Close()
            except Exception:
                pass

        # ---- Print per-camera summary ----
        print("\n=== Acquisition Summary ===")
        for name in stats:
            t = targets[name]
            s = stats[name]
            print(
                f"{name}: "
                f"requested={t}, saved={s['saved']}, "
                f"grab_failed={s['grab_failed']}, invalid_results={s['invalid_results']}, "
                f"save_errors={s['save_errors']}"
            )

# ====== Main ======
def main():
    # Create base and per-camera folders BEFORE starting the watchdog
    camera_dirs = ensure_base_and_cam_dirs(camera_configs)

    # Launch watchdog GUI AFTER dirs exist
    threading.Thread(
        target=launch_watchdog_viewer,
        args=(camera_dirs, 1.0),   # adjust refresh if you like
        daemon=True
    ).start()

    # Event-driven acquisition from all enabled cameras
    acquire_images_event_driven(camera_configs)

# ====== CLI ======
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--list', action='store_true', help='List available cameras')
    args = parser.parse_args()

    if args.list:
        factory = pylon.TlFactory.GetInstance()
        devices = factory.EnumerateDevices()
        for i, d in enumerate(devices):
            print(f"[{i}] {d.GetModelName()} - SN: {d.GetSerialNumber()}")
    else:
        main()
