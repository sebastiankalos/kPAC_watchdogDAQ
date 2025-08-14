# kPAC Camera Acquisition and Watchdog System

This documentation explains **how to use, configure, and understand** the kPAC DAQ (Data Acquisition) + Watchdog live image viewer system.

---

## 1. Overview

This system allows you to:
- Acquire images from multiple Basler cameras simultaneously (event-driven or trigger mode).
- Automatically save images with timestamped filenames in separate folders per camera.
- Launch a **Watchdog Viewer** that displays the latest image from each camera folder in real time.
- Detect and report **grab errors** (bandwidth, incomplete grabs, etc.).
- Keep a **summary** of acquisition success/failure counts.
- Save **camera configuration files** alongside the captured images for documentation.

The scripts are designed so that a new user can:
- Edit **a few variables** at the top of `main.py` to configure acquisition and display.
- Enable/disable cameras quickly without deleting their settings.
- Control **image display scaling** (brightness/contrast) per camera.

---

## 2. Installation Requirements

### Python version:
- Python **3.9+** recommended.

### Required libraries:
```
pypylon
Pillow
numpy
matplotlib
```
**Installation:**
```bash
pip install pypylon Pillow numpy matplotlib
```
> If using Conda:
```bash
conda install -c basler pypylon
conda install pillow numpy matplotlib
```

---

## 3. File Structure

When you run the script:
```
SAVE_ROOT/
    CameraName1/
        CameraName1_shot_YYYYMMDD_HHMMSS_mmm_n001.tiff
        CameraName1_shot_YYYYMMDD_HHMMSS_mmm_n002.tiff
        camera_settings.txt
    CameraName2/
        ...
    README.md   (automatically generated)
```
Each camera’s folder stores **only that camera's images**.

---

## 4. Configuring Cameras

Inside `main.py`, find `camera_configs`:
```python
camera_configs = [
    {
        'Name': 'Interferometry1',
        'SerialNumber': '21777901',
        'ShotsToTake': 5,
        'Settings': {
            'Enabled': True,
            'Gain': 0,
            'ExposureTime': 1000,
            'PixelFormat': 'Mono12',
            'Height': 1026,
            'Width': 1282,
            'TriggerSource': 'Line1',
        },
        'Display': {
            'vmin': 0,
            'vmax': 4095
        }
    },
    ...
]
```
### Key fields:
- **Name** → Folder name and prefix in filenames.
- **SerialNumber** → Unique Basler camera serial.
- **ShotsToTake** → Override `NUM_IMAGES_DEFAULT` for this camera only.
- **Settings.Enabled** → `True` or `False` to activate/deactivate without deleting.
- **Display.vmin / vmax** → Control brightness for Watchdog display.

---

## 5. Global Settings

At the top of `main.py`:
```python
SAVE_ROOT = r"C:\path\to\save"
NUM_IMAGES_DEFAULT = 5
USE_TRIGGER = True
PROMPT_ON_OVERWRITE = True
REFRESH_INTERVAL = 1.0
INACTIVITY_TIMEOUT = 15.0
```
- **SAVE_ROOT**: Where all data and README will be saved.
- **PROMPT_ON_OVERWRITE**: If `True`, asks before deleting existing data. "No" aborts program.
- **INACTIVITY_TIMEOUT**: Watchdog stops if no new images appear for this many seconds.

---

## 6. Running the Script

```bash
python main.py
```
**Modes:**
- Normal run → acquires images and opens the Watchdog viewer.
- `--list` → Lists connected cameras without acquiring.

---

## 7. Filename Format

Images are named:
```
<Name>_shot_YYYYMMDD_HHMMSS_mmm_nNNN.tiff
```
- **YYYYMMDD_HHMMSS_mmm**: Timestamp down to milliseconds when saved.
- **nNNN**: Sequence number for that camera.

If a grab fails but data is still saved, filename contains:
```
FAIL
```
Example:
```
Interferometry1_shot_20250814_110914_132_FAIL_n005.tiff
```

---

## 8. Watchdog Viewer

- Shows **latest image** per enabled camera.
- **Overlay text**: folder name, total image count.
- **Refresh counter** with blinking dot shows the window is alive.
- Stops after `INACTIVITY_TIMEOUT` seconds without new images.

Display scaling:
- **Per camera vmin/vmax** are set in `camera_configs`.
- Works with 8-bit, 12-bit, or 16-bit images.

---

## 9. Error Handling

Possible messages:
- **Grab failed**: The camera did not return a valid image.
- **Buffer incompletely grabbed**: Network bottleneck; may require hardware tuning.
- **Invalid results**: Empty or corrupted grab.

At end, you’ll see a summary:
```
=== Acquisition Summary ===
Interferometry1: requested=5, saved=5, grab_failed=1, invalid_results=0, save_errors=0
...
```

---

## 10. Adding a New Camera

1. Copy an existing dictionary in `camera_configs`.
2. Change:
   - `Name`
   - `SerialNumber`
   - `Settings` as needed.
3. Set `Enabled=True`.
4. Set `vmin/vmax` for display if desired.

---

## 11. Tips

- For high trigger rates, ensure network interface is tuned using **pylonGigEConfigurator**.
- Save location should be on a fast SSD to avoid bottlenecks.
- Use Mono12/Mono16 for scientific imaging — Watchdog will downscale only for display.

---

## 12. License & Attribution

This script was developed for kPAC Lab DAQ system with Basler cameras.  
Feel free to adapt for your lab’s needs.
