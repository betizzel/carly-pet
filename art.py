"""Generate Carly Pet's original 96 × 104 pixel character cels with Pillow."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).with_name("Artwork")
INK, PLUM, CREAM, WHITE = "#282039", "#50304a", "#fff1cd", "#fffbeb"
SUN, GOLD = "#ffe674", "#f08b31"
MINT, PINE, AQUA = "#55e4be", "#136572", "#abffda"
PEACH, RUST, RED = "#ff9947", "#ad3940", "#ec5936"
LILAC, GRAPE, ICE = "#ad95f5", "#7054ad", "#fdf1ff"


class Cel:
    def __init__(self):
        self.im = Image.new("RGBA", (96, 104))
        self.d = ImageDraw.Draw(self.im)
        self.x = self.y = 0

    def oval(self, x, y, rx, ry, color, edge=None, width=2):
        x, y = x + self.x, y + self.y
        self.d.ellipse((x-rx, y-ry, x+rx, y+ry), fill=color, outline=edge, width=width)

    def poly(self, color, *points, edge=None, width=2):
        self.d.polygon([(x+self.x, y+self.y) for x, y in zip(*[iter(points)] * 2)],
                       fill=color, outline=edge, width=width)

    def line(self, color, *points, width=2):
        self.d.line([(x+self.x, y+self.y) for x, y in zip(*[iter(points)] * 2)],
                    color, width=width, joint="curve")

    def star(self, x, y, r, color=SUN):
        self.poly(color, x,y-r, x+1,y-1, x+r,y, x+1,y+1, x,y+r, x-1,y+1, x-r,y, x-1,y-1)
        self.oval(x,y,1,1,WHITE)

    def tail(self, name, wag):
        if name == "Pippin":
            self.poly(RUST, 53,91, 55,80, 66,75, 74,66, 78,55+wag, 84,51+wag, 91,56+wag,
                      94,68+wag, 91,79, 84,88, 73,92, edge=INK)
            self.poly(RED, 64,89, 65,78, 75,68, 81,56+wag, 88,57+wag, 91,66+wag, 85,78, 75,86)
            self.poly(CREAM, 75,69+wag, 79,56+wag, 84,53+wag, 90,58+wag, 92,69+wag, 85,65+wag, 80,65+wag)
            self.poly(PLUM, 71,73, 76,67+wag, 82,67+wag, 92,72+wag, 89,79, 81,74)
            self.poly(PLUM, 63,81, 69,76, 77,81, 82,87, 75,90, 71,85)
        elif name == "Luma":
            for x, y in [(76,78), (69,83), (69,75)]:
                self.oval(x,y+wag,9,9,ICE,GRAPE)
            self.oval(71,78+wag,9,8,ICE)
        else:
            self.poly(PINE, 54,91, 60,81, 75,78, 82,70+wag, 87,65+wag, 87,80, 81,87, 68,92, edge=INK)
            self.line(MINT, 67,84, 78,80, 84,73+wag, width=4)
            self.poly(MINT, 82,73+wag, 76,64+wag, 79,56+wag, 85,62+wag, 91,55+wag,
                      94,66+wag, 89,72+wag, edge=INK)
            self.line(AQUA, 86,69+wag, 90,61+wag)
            self.poly(PINE, 30,83, 17,78, 14,74, 4,75, 9,67, 6,58+wag, 17,60+wag, 29,71, edge=INK)
            self.poly(MINT, 12,63+wag, 21,67, 24,74, 16,71, 10,72, 13,68)

    def torso(self, name, pose, t):
        coat, shadow, bib = {"Pippin": (RUST, PLUM, CREAM), "Luma": (LILAC, GRAPE, ICE),
                             "Clover": (MINT, PINE, CREAM)}[name]
        self.oval(47,75,22,19,shadow,INK)
        self.oval(46,74,19,16,coat)
        self.oval(47,79,13,11,bib)
        if name == "Clover":
            for y in (80, 85):
                self.line("#ebbc76", 39,y, 46,y+1, 54,y, width=1)
        for side in (-1, 1):
            offset = side * [0,3,4,2,0,-2,-4,-3][t] if pose == "drag" else 0
            fx = 47 + side*12 + offset
            fy = 90 - max(0, offset*side)
            self.oval(fx,fy,8,5,shadow,INK)
            self.oval(fx-1,fy-1,4,2,coat if name != "Luma" else ICE)
            self.line(bib, fx-3,fy, fx-3,fy+1, width=1)
        scarf, dark = {"Pippin": (MINT,PINE), "Luma": ("#ff82a9", "#9c386c"),
                       "Clover": ("#ff9b51", "#a04442")}[name]
        flap = [0,1,1,0,-1,-1,0,0][t]
        self.poly(scarf, 32,69, 21,70, 11,79+flap, 17,80+flap, 16,85+flap, 28,81, 38,73, edge=INK)
        self.line(dark, 20,81+flap, 30,73, width=3)
        self.oval(47,69,22,8,dark,INK)
        self.oval(47,68,20,6,scarf)
        self.oval(45,76,5,5,GOLD,INK)
        self.oval(45,75,3,3,SUN)
        self.oval(44,74,1,1,WHITE)
        self.line(PLUM, 44,78, 46,78, width=1)
        for side in (-1, 1):
            raised = pose == "yay" or (pose == "drag" and side == 1)
            x, y = (47+side*24, 67+flap) if raised else (47+side*17, 79+flap)
            if pose == "work":
                x, y = 47+side*20, 80+(2 if (t%2 == 0) == (side == 1) else -2)
            self.oval(x,y,6,7,shadow,INK)
            self.oval(x-1,y-2,4,3,bib if name == "Luma" else coat)
            if raised:
                self.oval(x,y,2,2,"#ffa895")

    def panda(self, twitch):
        for s in (1,-1):
            x = 47+s*23
            y = 27 + (twitch if s < 0 else 0)
            self.oval(x,y,12,14,PEACH,INK)
            self.oval(x,y+1,9,10,CREAM)
            self.oval(x-s,y+3,7,8,PLUM)
            self.oval(x-s,y+5,4,5,"#ec7980")
        self.oval(47,47,32,26,RUST,INK)
        self.oval(47,44,29,21,RED)
        self.oval(44,39,23,15,PEACH)
        self.poly(PEACH, 29,33, 31,24, 37,26, 39,18, 45,21, 53,17, 51,23, 58,26, 53,32, edge=INK)
        self.oval(44,33,16,7,PEACH)
        self.line("#ffd78a", 35,30, 41,26, 45,26)
        for s in (-1,1):
            x = 47 + s*16
            self.oval(x,55,16,13,CREAM)
            self.poly(CREAM, x,54, x+15*s,49, x+13*s,55, x+19*s,56, x+13*s,61, x+15*s,63, x,65)
            self.oval(x-s*3,51,9,12,RUST)
            self.oval(x-s*4,50,8,10,"#a94a3a")
            self.line(CREAM, x-5,40, x-2,37, x+3,36, width=4)
        self.oval(47,61,17,9,CREAM)
        self.oval(45,59,11,7,WHITE)

    def rabbit(self, twitch):
        self.poly(LILAC, 27,35, 18,22, 18,13, 22,8, 29,8, 37,14, 40,25, 37,36, edge=INK)
        self.poly("#ffb5cc", 28,29, 22,17, 23,13, 27,13, 33,18, 35,29)
        self.oval(68,28+twitch,16,11,LILAC,INK)
        self.oval(78,36+twitch,9,14,GRAPE,INK)
        self.oval(77,34+twitch,8,11,LILAC)
        self.line("#ead4ff", 70,21+twitch, 78,24+twitch, 81,29+twitch, width=3)
        self.oval(47,48,31,25,GRAPE,INK)
        self.oval(46,46,29,21,LILAC)
        self.oval(45,44,26,18,"#d9c5ff")
        self.oval(46,54,26,15,ICE)
        self.oval(36,48,12,11,ICE)
        self.oval(57,48,12,11,ICE)
        self.line(WHITE, 30,33, 35,30, 41,29)
        self.oval(67,34,7,7,GRAPE)
        self.star(67,33,7)
        self.oval(69,27,1,1,WHITE)

    def dragon(self, twitch):
        for s in (1,-1):
            x = 47+s*21
            self.poly(GOLD, x-8,32, x-6,24, x+6*s,14+twitch, x+8*s,25, x+5*s,34, edge=INK)
            self.line(SUN, x,25, x+5*s,20+twitch, width=3)
            self.poly(MINT, x,37, x+16*s,31, x+14*s,41, x+9*s,47, x,48, edge=INK)
            self.line(PINE, x+6*s,41, x+12*s,36)
        self.line(PINE,47,28, 45,18, width=3)
        self.poly("#9ecf55",45,22, 35,20, 31,11, 40,11, 47,17, edge=INK)
        self.poly("#c7ee63",45,21, 49,12, 60,9, 58,17, 52,21, edge=INK)
        self.oval(47,47,31,26,PINE,INK)
        self.oval(46,45,29,22,MINT)
        self.oval(44,40,25,15,"#83f2be")
        self.oval(46,59,22,12,CREAM,INK,1)
        self.oval(46,57,20,9,CREAM)
        self.oval(41,32,4,3,MINT)
        self.oval(49,36,2,2,MINT)
        self.line(WHITE,30,34, 34,31, 36,31)
        for x in (42,51):
            self.oval(x,57,1,1,PLUM)

    def face(self, name, pose, t):
        eyes = 49 if name == "Clover" else 51
        eyes += 2 if pose == "work" else 0
        for s in (-1,1):
            x = 46 + s * (15 if name == "Clover" else 12)
            if pose == "yay":
                self.line(INK, x-4,eyes+1, x-1,eyes-3, x+2,eyes-3, x+4,eyes+1, width=3)
            elif (pose == "idle" and t == 5) or (pose == "work" and t == 6):
                self.line(INK, x-4,eyes, x,eyes+1, x+4,eyes)
            else:
                self.oval(x,eyes,5,6,INK)
                self.oval(x,eyes+2,3,3,"#654574")
                self.oval(x,eyes+1,3,3,INK)
                self.oval(x-2,eyes-3,1,1,WHITE)
                self.oval(x+2,eyes+2,1,1,"#cbaaff")
                if pose == "oops":
                    self.line(INK, x+s*4,eyes-8, x-s*2,eyes-11)
            self.oval(x+6*s,eyes+7,4,2,"#ff998c" if name != "Luma" else "#ffacce")
        if name != "Clover":
            self.poly(INK, 43,56, 49,56, 49,58, 46,60, 43,58)
        if pose in ("oops", "yay"):
            self.oval(46,63,3 if pose == "oops" else 4,3,PLUM,INK,1)
            if pose == "yay":
                self.oval(46,64,2,1,"#ff8b88")
        else:
            self.line(PLUM, 41,61, 43,63, 46,61, 49,63, 51,61, width=1)

    def laptop(self, t):
        self.poly("#403b68", 25,76, 69,76, 66,94, 28,94, edge=INK)
        self.poly("#7568ab", 27,76, 67,76, 65,91, 30,91)
        self.poly("#9c91df", 27,76, 53,76, 37,91, 30,91)
        self.line("#ded3ff", 28,77, 66,77, width=1)
        self.line(INK, 24,94, 70,94, width=4)
        self.line("#beb2f8", 25,93, 69,93)
        self.line(AQUA, 41,82, 45,85, 41,88)
        if t < 5:
            self.line(AQUA, 48,88, 53,88)


def render(name, row, t):
    pose = ("idle", "drag", "drag", "yay", "oops", "work")[row]
    c = Cel()
    wag = [0,-1,-2,-1,0,1,2,1][t]
    c.y = {"idle":0, "drag":-abs(wag), "yay":[1,2,-2,-5,-5,-3,0,1][t],
           "oops":1, "work":0}[pose]
    c.tail(name, wag)
    c.torso(name, pose, t)
    base = c.y
    c.y += {"idle":min(1, max(-1, wag)), "drag":-1, "yay":0, "oops":2,
            "work":[2,1,2,1,2,2,0,1][t]}[pose]
    c.x = {"drag":3, "oops":[0,-2,2,-2,1,0,0,0][t], "work":wag//2}.get(pose,0)
    twitch = [0,0,0,0,1,2,0,0][t]
    {"Pippin": c.panda, "Luma": c.rabbit, "Clover": c.dragon}[name](twitch)
    c.face(name, pose, t)
    c.x, c.y = 0, base
    if pose == "work":
        c.laptop(t)
        for i in range(3):
            c.oval(68+i*8, 11-(3 if t//2 == i else 0), 2, 2, AQUA if t//2 == i else MINT, INK, 1)
    if pose == "oops":
        y = 32 + t
        c.poly("#62caf8", 77,y-9, 83,y, 82,y+4, 77,y+6, 72,y+4, 71,y, edge=INK)
        c.line(WHITE, 74,y+1, 75,y+3)
    if pose == "yay":
        for x,y,r in [(9,29,5), (84,19,5), (15,55,3), (83,47,4)]:
            c.star(x, y - t, r + wag//2)
    if row == 2:
        c.im = c.im.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    alpha = c.im.getchannel("A")
    out = Image.new("RGBA", c.im.size)
    ImageDraw.Draw(out).ellipse((20,91,76,98), fill=(31,20,58,65))
    out.paste((255,247,230,235), mask=alpha.filter(ImageFilter.MaxFilter(5)))
    out.paste(INK, mask=alpha.filter(ImageFilter.MaxFilter(3)))
    out.alpha_composite(c.im)
    return out


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for pet in ("Pippin", "Luma", "Clover"):
        sheet = Image.new("RGBA", (768,624))
        for row in range(6):
            for t in range(8):
                sheet.paste(render(pet,row,t), (96*t,104*row))
        sheet.save(OUT / (pet + ".png"))
    icon = Image.new("RGBA", (112,112))
    icon.paste(render("Pippin",0,0), (8,4))
    icon.resize((1024,1024), Image.Resampling.NEAREST).save(OUT / "CarlyPet.png")
