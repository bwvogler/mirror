# Getting the Mirror to show the page

This covers the **older Qualcomm Mirror** (APQ8016, Android 6.0.1). It relies on the community
project [TimStewartJ/lululemon-mirror-repurpose](https://github.com/TimStewartJ/lululemon-mirror-repurpose)
("Mirror Home"), which replaces the home screen over USB without changing the board or the
bootloader. Nothing here has been tested by this project on a real unit: treat the upstream
[getting-started guide](https://github.com/TimStewartJ/lululemon-mirror-repurpose/blob/main/docs/getting-started.md)
as the authority and this page as the short version.

**Read first**

- The Mirror has no touchscreen. All setup is done from a computer over USB.
- Upstream tooling is written for Windows/PowerShell. Other systems are not documented.
- The bootloader is locked and there is no known way to re-flash a bricked unit. Follow the
  upstream steps exactly; never reboot with the optional "system helper" installed.
- Upstream reports a memory leak: expect to power-cycle the Mirror about every 9 days.

## 1. Check that your unit is supported

Connect a data-capable USB cable from the Mirror to the computer (upstream does not document the
port location; see its provisioning doc), then:

```
adb devices -l
adb shell getprop ro.build.fingerprint
```

The fingerprint must be exactly

```
mirror/mirror/msm8916_64:6.0.1/IFC-6309-2.0-MIR/329:user/release-keys
```

If it differs, stop and use the [fallback](#fallback-raspberry-pi).

## 2. Authorize USB debugging without a touchscreen

If `adb devices -l` says `unauthorized`, the "Allow USB debugging?" dialog is on the mirror.
Answer it with a keyboard sent over USB:

```
adb kill-server
scrcpy --otg --keyboard=aoa --mouse=disabled
```

Use Tab / Space / Enter to tick "Always allow from this computer" and accept. Close scrcpy, then
`adb start-server` and `adb devices -l` should say `device`.

## 3. Install Mirror Home

Follow upstream stages 3 to 7: back up the three factory APKs, install Mirror Home, pair a
browser, join Wi-Fi (WPA2 personal networks only), select Mirror Home as HOME, verify after a
reboot.

## 4. Point it at this dashboard

Start the dashboard on an always-on machine on the same Wi-Fi (see the README), then either:

- In the Mirror's web controls: **Display > What the mirror shows > Web page**, enter
  `http://<dashboard-machine-ip>:8080/`; or
- From a computer, with a token from pairing (**Settings > Paired devices > Show code**, then
  `POST /api/v1/pair`):

  ```
  export MIRROR_TOKEN=...
  python tools/point_mirror.py --mirror <mirror-ip> --url http://<dashboard-machine-ip>:8080/ \
      --wake 06:30 --sleep 22:00
  ```

  This also sets a daily wake/sleep schedule and wake-on-motion (the Mirror's camera detects
  movement locally; no images leave the device).

Try `http://<dashboard-machine-ip>:8080/demo` first to check legibility through the glass before
connecting your calendar.

If the dashboard machine is unreachable, Mirror Home shows its own clock and retries every minute.

## Going back

The factory launcher stays installed. To return to it:

```
adb shell am force-stop dev.mirror.repurpose
adb shell am start -n com.mirror.launcher/.SplashActivity
adb shell am start -a android.settings.HOME_SETTINGS   # choose the default home app
```

## Fallback: Raspberry Pi

For newer (NXP) units, or if USB debugging cannot be authorized: replace the display driver board
with an off-the-shelf LVDS-to-HDMI board and drive the panel from a Raspberry Pi running a
full-screen browser pointed at this dashboard. See [olm3ca/mirror](https://github.com/olm3ca/mirror)
for panel identification and wiring. The built-in camera and microphone are lost on this route.
Newer units can alternatively be re-flashed to Linux:
[lemonademirror](https://github.com/ikiiftekhar2/lemonademirror).
