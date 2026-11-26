# Two-zone sandbox prototype

The Windows development stage runs Observatory and Crossroads side by side. Each zone has a headless game process and a shared world for its visitors. Players connect through Direct IP. Each player has a saved character and a current zone. The stock exits between these two maps save and transfer the player who approaches them. Other players stay on their maps.

This prototype retains the co-op rules for trading, quest rewards and party wipes within a zone. Personal quest progression, an independent economy and individual respawn rules remain open. The host process uses the stock host character as an anchor. Characters arrive near that anchor. The existing zone travel screen behavior is replaced by relaunching the traveler at the destination.

## Prepare the game stage

Use Windows Steam Beta 0.4.11, build 25791982, and the `sandbox/two-zones` branch. Prepare a Windows development stage from that checkout. The rc-9ce343b ZIP supplies the UE4SS runtime, Project Silverfish signatures and native add-on. [Base release](https://github.com/hypnotoadtrance/silverfish-coop/releases/tag/rc-9ce343b)

Clone the branch and extract the release ZIP separately. Install the checkout's Python requirements in a virtual environment, or use Python 3.14 with the bundle's versioned `site-packages` directory on `PYTHONPATH`. Run the following from the checkout after setting the first three paths for your PC.

```powershell
$sfStock = 'C:\Path\To\Project Silverfish'
$sfRelease = 'C:\Path\To\Extracted-RC-9ce343b'
$sfWork = 'C:\Path\To\SandboxWork'
$sfBundle = Join-Path $sfRelease 'SilverFish\Binaries\Win64'
$sfLoader = Join-Path $sfWork 'loader'
New-Item -ItemType Directory -Force (Join-Path $sfLoader 'ue4ss') | Out-Null
Copy-Item -LiteralPath "$sfBundle\dwmapi.dll" -Destination $sfLoader
Copy-Item -LiteralPath "$sfBundle\ue4ss\UE4SS.dll","$sfBundle\ue4ss\UE4SS-settings.ini" -Destination "$sfLoader\ue4ss"
python -B -m tools.silverfish --work $sfWork stage --source $sfStock --ue4ss $sfLoader `
    --signatures "$sfBundle\ue4ss\UE4SS_Signatures" --cpp-runtime "$sfBundle\ue4ss\UE4SS.dll" `
    --cpp-addon "$sfBundle\ue4ss\Mods\SilverfishCoopNative\dlls\main.dll"
```

## Start the server and join

Open a terminal in the source checkout for each process. Activate the same Python environment and set `$sfWork` to the staged workspace on that PC. Run `serve` first and wait for both zones to report **ready** before starting clients.

```powershell
# Server terminal
python -B -m tools.silverfish.sandbox --work $sfWork serve
# First client terminal
python -B -m tools.silverfish.sandbox --work $sfWork play --profile scout --name Scout --zone observatory
# Second client terminal
python -B -m tools.silverfish.sandbox --work $sfWork play --profile ranger --name Ranger --zone crossroads
```

For a private LAN server, add `--bind <LAN-IP> --password` to `serve` and `--host <LAN-IP> --password` to each `play` command. Both UDP ports must be reachable. The defaults are 7777 and 7778. [Direct IP requirements](PLAYING-COOP.md#join-from-the-co-op-title)

The zone option sets the starting map for a new profile. Reuse the profile to return to the saved character and last zone. Walk through the Observatory–Crossroads exit to switch zones, or request a switch from another terminal.

```powershell
python -B -m tools.silverfish.sandbox --work $sfWork travel --profile scout crossroads
python -B -m tools.silverfish --work $sfWork action --profile scout leave-session
python -B -m tools.silverfish.sandbox --work $sfWork stop
```

`leave-session` saves that character. `stop` checkpoints both worlds and active characters.

## Verification

Two local headless clients started in different zones, met in Crossroads after the first player took the Observatory exit, and split again when that player returned through the Crossroads exit. Both transfers restored the same character from a verified save. The second client stayed connected. The focused campaign, Direct IP, link and runtime suite passed 106 tests.
