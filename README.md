# CubeRun

A tiny fullscreen stealth game. No setup, no extra files.

## Run

Double-click `cuberun.exe`, or from a terminal:

```powershell
cuberun.exe --game
The game opens fullscreen on a 16×10 grid. --game runs the game only.
Controls
Key	Action
↑ / ↓ / ← / →	Move one cell
Esc	Toggle fullscreen
How to play
- You are the blue cell.
- Collect all 4 yellow keys scattered around the map.
- Reach the exit — it turns green once every key is collected.
- Avoid 3 red guards. They wander randomly each tick. You're caught if a guard shares your cell or stands directly next to you.
- Clear a round: +1 score, fresh keys, fresh guards. Getting caught resets the round — your score is kept.
