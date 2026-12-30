# Spectra

Spectra is a Linux desktop app that turns an entire audio file into a spectrogram and exports it as a PNG at up to 8K resolution.

[![Spectrogram of a stereo test signal with a rising sweep and a steady 18 kHz tone](examples/spectrogram.png)](examples/spectrogram.png)

## Getting started

With the [build dependencies](#build-and-install) installed, run the app directly from a fresh checkout.

```sh
gh repo clone zzylos/spectra
cd spectra
make run
```

Drag a recording onto the **Spectra** desktop icon or anywhere in its window. You can also search for **Spectra** in KDE and choose **Open audio**. The app analyzes the first audio stream from the first file dropped into the window. All audio processing runs on your computer.

## Saving an image

1. Click the size beside **Export PNG**. Choose **4K** for 3840 × 2160, **8K** for 7680 × 4320, or **1080p** for 1920 × 1080.
2. Keep **Include title, axes and scale** checked for an annotated image with the source filename. Clear it to export only the colored plot, without text or grid lines.
3. Click **Export PNG** or press **Ctrl+S**. The save dialog starts in Downloads and suggests a name ending in `-spectrogram.png`. Choose a destination and save.

The default is a labeled 4K PNG. Spectra remembers the last resolution and label preference used for a successful export. Images are rendered directly from the analysis at the selected resolution. You can export at 8K with a small window.

## Reading the plot

Time runs from left to right. Frequency increases from bottom to top. Color shows the peak spectral level in dBFS, with 0 dBFS at the top of the legend. Hover over the plot for a reading and click to pin or release it.

- **All channels** keeps the strongest signal at each time and frequency so stereo channels cannot cancel each other. Use the channel menu to isolate one.
- **Hann Auto** selects an analysis window based on the sample rate and estimated duration. A longer window separates nearby frequencies. A shorter window makes rapid transients easier to see.
- **Linear** shows the full range from DC to half the native sample rate. **Logarithmic** gives more space to bass frequencies and normally begins at 20 Hz.
- **Ember** opens the palette chooser. **Classic** gives a rainbow scale. Lower the displayed minimum from −100 dB to −120 dB to reveal quieter detail.

| Shortcut | Action |
| --- | --- |
| Ctrl+O | Open a recording |
| Ctrl+S | Export PNG |
| G | Toggle grid |
| F11 | Toggle full screen |
| Esc | Cancel an operation, dismiss a message, release a pin or exit full screen |
| Ctrl+W | Close the recording |
| F1 | Show shortcuts |
| Ctrl+Q | Quit |

## Command line

```sh
spectra "recording.flac"
spectra "recording.flac" --export "recording.png" --size 8K
spectra "recording.flac" --export "plot.png" --plot-only
```

Command-line exports run without a display, use the default analysis and colors, and refuse to replace an existing file.

## Build and install

The app uses Python 3, PySide6 including QtSvg, FFmpeg and FFprobe, and the single-precision FFTW 3 runtime. Building needs GNU Make and a C++17 compiler. Fedora package names include `python3-pyside6`, `ffmpeg`, `fftw-libs-single`, `make`, and `gcc-c++`. The test suite also needs QtTest and FFmpeg encoders for MP3, AAC, Vorbis, Opus, AIFF and FLAC.

```sh
make
make test
make install
```

Installation copies the runtime into `~/.local/share/spectra/`, adds `~/.local/bin/spectra`, installs `~/.local/share/applications/spectra.desktop`, and creates `Spectra.desktop` on the configured desktop. It leaves default media players alone. Run `make install` again after editing the project. To uninstall, remove those four installed items. Preferences live in `~/.config/Spectra/Spectra.conf`.

## How it works

FFmpeg streams native-rate float samples through a pipe. Spectra uses overlapping periodic Hann windows with an 8,192-point real FFT and zero padding for shorter windows. It calibrates the one-sided amplitude scale to a full-scale bin-centered sine. The amplitude readout measures the spectral peak.

The renderer keeps the maximum per frequency across the windows covered by each time column. Storage is bounded to 16,384 columns of 4,097 bins. The time axis uses the actual decoded sample count even if the container duration is missing or inaccurate. As with any spectrogram, image dimensions, window length, recording length and sample rate all affect how much detail can be distinguished.
