# kPAC Watchdog DAQ

This project provides a combined **Basler camera data acquisition system** (DAQ) and a **real-time "watchdog" viewer** for monitoring the latest captured images.

It is designed for **multi-camera synchronized or event-driven acquisition** using the [pypylon](https://github.com/basler/pypylon) library, with features for:

- Per-camera configuration
- Flexible triggering (hardware or software)
- Automatic image saving with precise timestamped filenames
- Real-time monitoring of image folders in a grid view
- Per-camera display scaling (brightness/contrast)
- Automatic tracking of grab/save failures
- Human-readable warnings for incomplete grabs
- Safe overwrite prompts to avoid accidental data loss

---

## 1. Installation

### Required Python packages
Make sure you have the following installed in your environment:

```bash
pip install pypylon Pillow numpy matplotlib
```

If you use **conda**, you may need:

```bash
conda install -c conda-forge pillow numpy matplotlib
pip install pypylon
```

> ⚠ **Note:** `pypylon` is **not available** via `conda`, only via `pip`.

---

## 2. Quick Start

1. **Configure your cameras** inside the `camera_configs` list in `main_watchdogDAQ.py`.
2. Set the **SAVE_ROOT** path at the top of `main.py` to your desired output directory.
3. Run:
   ```bash
   python main_watchdogDAQ.py
   ```
4. If the output folder exists, you will be prompted:
   ```
   WARNING: The output directory already exists:
     C:\path\to\your\save_folder
   Delete it and all its contents? [y/N]:
   ```
   - **y** → old images are deleted, fresh acquisition starts.
   - **n** → program aborts (no accidental overwrites).

---

## 3. How Cameras Are Configured

Cameras are defined in the `camera_configs` list:

```python
camera_configs = [
    {
        'Name': 'Interferometry1',
        'SerialNumber': '21777901',
        'Settings': {
            'Enabled': True,
            'Gain': 0,
            'ExposureTime': 1000,
            'PixelFormat': 'Mono12',
            'Height': 1026,
            'Width': 1282,
            'TriggerSource': 'Line1',
        },
        'ShotsToTake': 5,
        'DisplayVmin': 0,
        'DisplayVmax': 4095
    },
    ...
]
```

- **Name** → used in folder names and filenames.
- **SerialNumber** → exact SN from `pypylon` (run `python main.py --list` to see available cameras).
- **Enabled** → `True` to include in acquisition, `False` to skip.
- **ShotsToTake** → optional; overrides `NUM_IMAGES_DEFAULT`.
- **DisplayVmin/DisplayVmax** → per-camera brightness/contrast in the viewer.
- **PixelFormat** → `Mono8`, `Mono12`, or `Mono16` recommended.
- **Offsets, Width, Height** → ROI settings.
- **TriggerSource** → e.g., `Line1` for hardware sync.

---

## 4. File Naming Scheme

Images are saved in TIFF format with **precise timestamps**:

```
<Name>_shot_YYYYMMDD_HHMMSS_mmm_nXXX.tiff
```

Example:

```
Interferometry1_shot_20250814_110334_126_n001.tiff
```

- `YYYYMMDD_HHMMSS_mmm` → date/time down to **milliseconds**.
- `_nXXX` → sequential shot index for that camera.
- If grab failed and partial image was saved, filename includes `_FAIL`.

---

## 5. Watchdog Viewer

After starting acquisition, a **viewer window** appears:

- Displays **most recent image per camera** in a grid.
- **Overlay** in top-left: camera name + total images saved so far.
- **Title** bar shows refresh counter and current time.
- Auto-refresh every `REFRESH_INTERVAL` seconds.
- **Stops automatically** if no new images for `INACTIVITY_TIMEOUT` seconds (0 disables timeout).

---

## 6. Failure Detection

The system tracks:

- **Grab failures** → camera did not deliver a complete image (e.g., bandwidth issue).
- **Invalid results** → `RetrieveResult` returned nothing or corrupt data.
- **Save errors** → file could not be written.

Failures are:
- Reported in the console with human-readable explanations.
- Counted in the end-of-run summary.
- Saved images from failed grabs have `_FAIL` in filename.

---

## 7. Per-Camera Brightness / Contrast

Set `DisplayVmin` and `DisplayVmax` in each camera’s config.

- Example for 12-bit camera:
  ```python
  'DisplayVmin': 0,
  'DisplayVmax': 4095
  ```
- Example for 8-bit camera:
  ```python
  'DisplayVmin': 0,
  'DisplayVmax': 255
  ```
These values affect **only the watchdog display**, not the saved data.

---

## 8. Per-Camera Settings Export

On start, the script writes a `camera_settings.txt` into **each camera’s folder** with:

- All camera parameters from the config.
- Timestamp of acquisition start.

This allows future reference of how each dataset was collected.

---

## 9. Common Scenarios

- **Multiple triggers per some cameras** → The event-driven acquisition loop will save all incoming frames up to the requested shot count **per camera**, so fast-trigger cameras can have extra frames without affecting others.
- **Hardware trigger lost** → Grab fails are logged and `_FAIL` images mark the corrupted files.
- **Viewer without acquisition** → You can launch the watchdog manually on any folder set.

---

## 10. Listing Cameras

Run:

```bash
python main.py --list
```

Example output:
```
[0] acA1300-60gm - SN: 21777901
[1] acA1920-40gm - SN: 24552367
```

Copy the SN into your camera config.

---

## 11. Summary

At the end of a run, you’ll see:

```
=== Acquisition Summary ===
Interferometry1: requested=5, saved=5, grab_failed=1, invalid_results=0, save_errors=0
...
```

---

## 12. Notes

- All timestamps use your **system clock** at save time (not trigger time).
- TIFF images are saved in their **native bit depth** (no scaling).
- The viewer uses scaled copies for display (so 12-bit → 8-bit visualization).

---

## 13. Troubleshooting

- **"buffer was incompletely grabbed"**  
  → Network bandwidth issue. Try:
    - Using shorter cables or better-quality CAT6.
    - Optimizing via `pylonGigEConfigurator`.
    - Increasing camera buffers.

- **Viewer closes immediately**  
  → Increase `INACTIVITY_TIMEOUT`.

- **Dark or washed-out images in viewer**  
  → Adjust `DisplayVmin`/`DisplayVmax` for that camera.

---

## 14. License

Use freely for research/engineering. No warranty.
