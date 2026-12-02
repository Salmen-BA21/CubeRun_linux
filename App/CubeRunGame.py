"""CubeRun fullscreen Tkinter puzzle for Linux.

Goal: collect keys, reach exit, avoid guards.
Grid 16x10; player starts near top-left; exit bottom-right; 3 guards; 4 keys; tick 180ms.
Escape toggles fullscreen/windowed; X closes. Canvas scales to window.
Requires python3 with Tk (python3-tk); no extra Python packages. No logs are created."""
import random
import tkinter as tk

CELL = 34
W, H = 16, 10
TICK_MS = 180

class CubeRunGame:
    def __init__(self, root):
        self.root = root
        self.root.title("CubeRun")
        self.root.resizable(True, True)
        self.root.attributes('-fullscreen', True)
        self.canvas = tk.Canvas(root, width=W * CELL, height=H * CELL, bg="#101820")
        self.canvas.pack(fill="both", expand=True)
        self.cell = CELL
        self.canvas.bind("<KeyPress>", self.on_key)
        self.canvas.bind("<Escape>", self.toggle_fullscreen)
        self.canvas.bind("<Configure>", self.on_resize)
        self.root.bind_all("<x>", self.close)
        self.root.bind_all("<X>", self.close)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.canvas.focus_set()
        self.score = 0
        self.fullscreen = True
        self.reset()
        self.tick()

    def toggle_fullscreen(self, event=None):
        self.fullscreen = not self.fullscreen
        self.root.attributes('-fullscreen', self.fullscreen)

    def close(self, event=None):
        self.root.destroy()

    def free_cell(self, exclude=()):
        while True:
            cell = (random.randrange(W), random.randrange(H))
            if cell not in exclude:
                return cell

    def reset(self):
        self.player = (1, 1)
        self.exit = (W - 2, H - 2)
        self.guards = [self.free_cell((self.player, self.exit)) for _ in range(3)]
        self.keys = [self.free_cell((self.player, self.exit, *self.guards)) for _ in range(4)]
        self.message = "Collect keys, reach exit. Avoid guards."

    def on_key(self, event):
        moves = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}
        if event.keysym not in moves:
            return
        dx, dy = moves[event.keysym]
        x, y = self.player
        nx, ny = x + dx, y + dy
        if 0 <= nx < W and 0 <= ny < H:
            self.player = (nx, ny)
        if self.player in self.keys:
            self.keys.remove(self.player)
        if not self.keys and self.player == self.exit:
            self.score += 1
            self.message = f"Clear! Score {self.score}"
            self.reset()
            self.message = f"Next round. Score {self.score}"

    def tick(self):
        self.guards = [
            random.choice([
                (self.guards[i][0] + dx, self.guards[i][1] + dy)
                for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))
                if 0 <= self.guards[i][0] + dx < W and 0 <= self.guards[i][1] + dy < H
            ])
            for i in range(len(self.guards))
        ]
        if self.player in self.guards or any(
            abs(self.player[0] - g[0]) + abs(self.player[1] - g[1]) <= 1
            for g in self.guards
        ):
            self.message = f"Caught! Score {self.score}"
            self.reset()

        self.draw()
        self.root.after(TICK_MS, self.tick)

    def rect(self, cell, color):
        x, y = cell
        c = self.cell
        self.canvas.create_rectangle(
            x * c + 2, y * c + 2,
            (x + 1) * c - 2, (y + 1) * c - 2,
            fill=color, outline=""
        )

    def on_resize(self, event):
        self.cell = max(8, min(event.width // W, event.height // H))
        self.draw()

    def draw(self):
        self.canvas.delete("all")
        for x in range(W):
            for y in range(H):
                self.rect((x, y), "#182636")
        self.rect(self.exit, "#1f6f43" if not self.keys else "#2a3f50")
        for key in self.keys:
            self.rect(key, "#f2c14e")
        for guard in self.guards:
            self.rect(guard, "#d64550")
        self.rect(self.player, "#4aa3df")
        self.canvas.create_text(
            8, 8, anchor="nw", fill="#e8eef7",
            text=f"Score {self.score}  |  {self.message}"
        )

if __name__ == "__main__":
    root = tk.Tk()
    CubeRunGame(root)
    root.mainloop()
