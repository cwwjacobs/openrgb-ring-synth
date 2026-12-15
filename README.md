# Ring Synth

**Audio-reactive fan lighting for Linux and OpenRGB · v0.2.0 beta 1**

Give the kick drum the rim and the bass line the center. Ring Synth listens to a playback monitor, splits the sound into frequency bands and sends LED colors to a local [OpenRGB SDK server](https://openrgb.org/sdk.html). The engine runs separately from the window, so closing Studio keeps the lights playing.

![Prism, Switchyard and Beat Relay responding to a simulated beat](docs/scenes.svg)

*These three scenes put the action on one fan. The animation uses synthetic band levels rendered by the engine.*

## Try it

Use a Linux desktop with Python 3.11+, Bash, Git, venv, util-linux and xdg-utils. For music, install the PulseAudio utilities providing `parec` and `pactl` and use PipeWire with its PulseAudio compatibility service. For live lighting, install [OpenRGB](https://openrgb.org/) separately. Studio opens in a GTK 3 window if system Python has PyGObject, GTK 3 and WebKit2 4.1. Otherwise it opens in your browser.

```sh
git clone --branch studio-v0.2 https://github.com/cwwjacobs/openrgb-ring-synth.git
cd openrgb-ring-synth
./scripts/install.sh
./scripts/launch.sh
```

The installer creates a local Python environment, a private profile and application menu entries for **Ring Synth Studio** and **Stop Ring Synth Studio**. It runs directly from this directory. Keep the checkout in place. No root access or third-party Python packages are required for the browser UI.

The first launch shows **Prism • Shared**. Play music and check the meters. Select your playback output under **Audio** if the meters stay still. To use the app without any SDK connection, run `./scripts/launch.sh --preview`. Stop that instance before launching in live mode.

![Studio scene library and five-band Prism preview with simulated levels](docs/studio.png)

## Connect the fans

1. Start OpenRGB's SDK server on `127.0.0.1:6742`. Make sure OpenRGB sees the intended controller and that it supports direct LED updates. Set the header size in OpenRGB before mapping.
2. In **Setup**, choose **Refresh status**, then expand **Controller and fan layout**. On a fresh profile, Ring Synth waits for you to select a header.
3. Choose the correct header and number of logical groups. The template needs 24 addresses per group, split into 8 inner and 16 outer LEDs. Applying it resets previous offsets. For other rings, use **Test LEDs and edit the map**.
4. Apply the template. Use **Test hub output** to check wiring and **Resume scene** to leave the test. A probe pauses playback and can light the entire selected header.

| Wiring | Mapping | Scenes to try |
| --- | --- | --- |
| Mirrored hub or splitter | One group for the shared signal | Prism • Shared, Switchyard • Shared, Beat Relay • Shared |
| Independently addressable chain | One group per fan in data order | Switchyard, Cascade Aurora, Night Swim |
| Five independent fans | Five groups | Original Prism, one frequency band per fan |

The **Preview** selector changes which group you see. Physical wiring determines what each fan receives. A powered hub can repeat the same data on every output. The engine only controls lighting. It does not change fan speed.

## Make a scene

Browse 16 Gemini scenes, eight Afterhours scenes and three shared-hub variations. Star favorites or search by scene name. **Save as** copies the current scene with your edits. **Edit** lets you stack effects, adjust colors, choose a target ring and tune frequency ranges, gain and beat response. Use the three-dot menu for JSON import and export.

| Shortcut | Action |
| --- | --- |
| / | Search scenes |
| Ctrl+S | Save edits |
| B | Toggle blackout when focus is outside controls |
| Ctrl+Shift+Q | Ask to stop the engine in the native window |

The browser interface is at `http://127.0.0.1:8765/`. The local API has no login. Keep both services on loopback. The original web controls remain at `/classic.html`. To stop the profile's engine, run `./scripts/stop.sh`. OpenRGB remains running for other applications. If you want the lights dark, switch them off in Studio first.

## Profiles and beta limits

- Saved scenes, session and map live under `~/.local/share/openrgb-ring-synth/studio/`. Logs and PID files are in `~/.local/state/openrgb-ring-synth/studio/`. The launcher honors XDG data and state directories. Back up your profile before replacing maps. The installer leaves edited scenes intact.
- If another instance uses port 8765, save your changes and stop that instance before launching Studio. The launcher refuses to take over another profile.
- The preview uses the mapped LED buffer. LED order, intake geometry, color reproduction and refresh limits vary by controller. The mapper can request a zone resize when a custom map changes the total length.
- A brief output stall has been reported on hardware. A delayed SDK response followed by a reconnect is one possible cause. Physical reproduction and verification are still open. Include the selected zone size, scene, OpenRGB version and any SDK message with a report. Remove private information from logs before sharing.

## Development

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest
```

Tests use synthetic audio, local sockets and mock controllers. The [build map](UKSLMap.md), [standards](Standards.md) and [earlier verification receipts](receipts/) document the project's history.

## License and attribution

Ring Synth is free software under the [GNU General Public License, version 2 or any later version](LICENSE) (`GPL-2.0-or-later`). This applies to Ring Synth's code and included presets. The project is an independent client of the [OpenRGB network SDK](https://openrgb.org/sdk.html). OpenRGB is a separate project by Adam Honse and contributors and is installed separately. See [OpenRGB's license](https://gitlab.com/CalcProgrammer1/OpenRGB/-/blob/master/LICENSE).
