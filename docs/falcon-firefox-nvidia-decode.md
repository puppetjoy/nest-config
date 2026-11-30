# NVIDIA hardware decoding in Falcon Firefox

Falcon alone opts in through `nest::gui::firefox::nvidia_vaapi_x11` in `data/host/falcon.yaml`. The managed Firefox launcher uses the NVIDIA VA-API direct backend for X11 launches. It disables **only** Firefox’s RDD media-decoder sandbox for these launches, so media decoding has less process isolation than stock Firefox. The accompanying AutoConfig sets a default hardware-decoding preference only when that launcher environment is present. No profile is edited, and Wayland launches and other hosts keep their existing configuration.

## Rollback

For an immediate opt-out, exit Firefox normally and launch a fresh instance from the X11 session with `NEST_FIREFOX_NVIDIA_VAAPI=0 /usr/local/bin/firefox`. Sending a URL to an existing instance does not change that instance’s sandbox. This opt-out assumes no externally supplied `MOZ_DISABLE_RDD_SANDBOX` override.

For a persistent rollback, set `nest::gui::firefox::nvidia_vaapi_x11: false` or remove the key from Falcon’s Hiera via the normal MR and CI flow. Publish the Puppet code, then use `bolt plan run nest::puppet::run targets=falcon 'tags=["nest::gui::firefox"]'`. Verify that the managed launcher no longer exports the RDD override and the AutoConfig no longer sets the hardware-decoding default. The restored policy applies to new Firefox processes. The separately managed VA-API package can stay installed.

## Requalification after driver or Firefox upgrades

Use a disposable Firefox profile in native X11 and play a loopback-only synthetic H.264 clip. Require the video to reach the end with presented frames and no playback error, and require both Firefox RDD hardware-frame logs and, where available, NVIDIA decoder activity for that exact RDD PID. `vainfo`, successful driver initialization and GPU compositing alone do not verify hardware playback.
