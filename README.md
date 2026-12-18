![Kagune artwork featuring a masked ghoul against a crimson moon](web/kagune.png)

# Kagune 赫子

A Tokyo Ghoul-inspired voice changer for Windows. Convert speech in real time with an NVIDIA GPU, import RVC voices, or turn an audio clip into a 48 kHz WAV. Audio processing runs on your PC.

## [Download Kagune.exe for Windows](https://github.com/black-reaper000/kagune-voice/releases/latest/download/Kagune.exe)

1. Save **Kagune.exe** and double-click it on 64-bit Windows 10 or 11. The executable includes its own Python runtime. You don't need to install Python, pip or the CUDA toolkit.
2. Stay online during the first launch. Kagune detects your GPU, downloads the engine and three models, and checks their SHA-256 hashes. Allow about **3.4 GB of downloads and 10 GB free space** for NVIDIA CUDA, or **620 MB of downloads and 2 GB free** for CPU. Reopen Kagune to retry interrupted setup.
3. Once the window opens, check the device in the header. Use a current NVIDIA driver for GPU acceleration. CPU mode can be too slow for live conversion. To force it, run `Kagune.exe --cpu` after the previous session exits.

Kagune reuses the downloaded files offline. It stores the runtime, models, log and imported voices in `%LOCALAPPDATA%\Kagune`. Keep the executable wherever you like. If you previously ran the source edition, close it and wait for its local service to exit before launching the EXE. The two editions have separate voice libraries.

The executable is unsigned. The [release page](https://github.com/black-reaper000/kagune-voice/releases/latest) includes `SHA256SUMS.txt` for comparison with `Get-FileHash .\Kagune.exe` in PowerShell.

## Run from source

1. Install 64-bit **Python 3.11** with the Windows Python launcher and an NVIDIA driver compatible with CUDA 12.8.
2. [Download the source ZIP](https://github.com/black-reaper000/kagune-voice/archive/refs/heads/main.zip) and extract it into a writable folder, or clone this repository.
3. Double-click **Kagune.cmd**. On first launch, setup creates a virtual environment, installs PyTorch and downloads three shared model files. Allow several gigabytes of disk space and an internet connection for setup.
4. Wait for the local window to open. Check the GPU name and CUDA indicator in the header. The app also has a CPU fallback, which may be too slow for live conversion.

## Choose a voice

| Preset | Sound |
| --- | --- |
| Anteiku | RVC v2 with a selectable speaker and RMVPE pitch tracking |
| Reaper | Lower pitch, starting at −6 semitones |
| Rabbit | Higher pitch, starting at +7 semitones |
| Clown | Metallic ring modulation |
| Human | Direct microphone signal at the default settings |

## Set up audio

1. Wear headphones, select your mic and choose the headphones under Output device. Keep your volume low at first.
2. Pick **Anteiku** and press **Start conversion**. Allow a few seconds for the first CUDA warm-up. Try different speakers or adjust Pitch in semitones. The other built-ins are audio effects.
3. Start at 60 ms. Try 40 ms for less delay or 80–120 ms for more headroom while gaming. Processing shows the time to convert one block. Live RVC adds a 60 ms overlap and lookahead window, plus the chosen block size, the playback reserve and device latency. The reserve starts at 20 ms, increases after an underrun and recovers during pauses.
4. For chat, send the output to **CABLE Input** or **VB-Cable (WDM-KS)** and select **CABLE Output** as your chat microphone. Use headphones as your chat output. If CABLE Output is missing, check playback and recording endpoints in Windows Sound. Restart Kagune after changing audio devices.

Live mode automatically compares recent playback with the mic signal and suppresses likely speaker echoes before conversion. If words repeat or get clipped on speakers, lower speaker volume and move the mic closer to your mouth. Headphones give the best isolation. This filter only runs during live conversion.

Use **Audio file** to convert a recording and save a 48 kHz mono WAV. The file limit is 100 MB and three minutes. No microphone is needed in file mode.

## Import a model

Use **Import voice** and select an exported RVC v1 or v2 .pth, optionally with a matching added_*.index file. Give the voice a name and press **Add to library**. You can drop both files onto the import dialog. Extract archives first. Use trusted models you have permission to use.

- Standard 32, 40 and 48 kHz RVC generator exports up to 400 MB are supported. Training checkpoints, ONNX, other model families, and raw audio samples are not voice models for this importer.
- Index files up to 1 GB may use standard FAISS FlatL2 or IVFFlat with flat centroids. Lower Index strength for less influence from the training features. Models without pitch conditioning have no pitch slider.
- Voice mix at 100% plays only the converted audio. At 0% it passes your input. Slide Noise gate to the far left to disable it.
- Imports are copied to voices/. Removing a voice moves the copy to voices/archive/. Original files stay where you chose them. Control and device preferences are stored locally in the browser profile.
- Live mode sends audio directly to the chosen output. There is no bundled virtual microphone driver.

## Troubleshooting

- For the EXE, check `%LOCALAPPDATA%\Kagune\kagune.log`. If the engine reports missing Microsoft runtime DLLs, install Microsoft's [Visual C++ x64 Redistributable](https://aka.ms/vs/17/release/vc_redist.x64.exe) and reopen Kagune.
- For the source edition, run `Setup.cmd` to repair dependencies and verify the shared model files against their SHA-256 checksums.
- For a diagnostic console, run `.venv\Scripts\python.exe app.py` from the project directory. The desktop launcher writes errors to `kagune.log`.
- The interface uses `127.0.0.1:17861`. Closing the window stops live conversion. The local service exits after about 100 seconds without a connected interface.
- Run `.venv\Scripts\python.exe -m unittest -v test_kagune` after setup to test conversion, indexing, resampling, echo suppression and playback recovery without opening a microphone.

## Build the Windows executable

From a Windows checkout with Python 3.11, run `py -3.11 packaging\windows\build.py`. The build uses the Windows .NET Framework compiler and downloads a checksum-pinned CPython embeddable distribution. It bundles only the listed source files, interface, licenses and interpreter. The outputs are `dist\Kagune.exe` and `dist\SHA256SUMS.txt`.

Run `Start-Process .\dist\Kagune.exe -ArgumentList '--self-test' -Wait -PassThru` in PowerShell to test a synthetic clip through the packaged engine without opening a microphone. Add `'--cpu'` as a second argument to test the CPU package. Check the exit code and the logs in `%LOCALAPPDATA%\Kagune`.

## Credits

The generator, support layers and RMVPE network in vendor/ are adapted from the [RVC Project](https://github.com/RVC-Project/Retrieval-based-Voice-Conversion-WebUI/tree/81eed5e8f68b6bed1789f682fe78cdd324495afc/infer) under its [MIT license](vendor/LICENSE). Module imports were localized and the RMVPE file was trimmed to the network. HuBERT, RMVPE and the Anteiku v2 40 kHz base generator come from [lj1995/VoiceConversionWebUI](https://huggingface.co/lj1995/VoiceConversionWebUI). Anteiku uses the included base generator's speaker embeddings.

Kagune is an independent fan project inspired by Tokyo Ghoul. The banner is an AI-generated illustration created for this interface.
