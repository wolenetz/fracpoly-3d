import math
from enum import StrEnum, auto
from build123d import *

# create a 3D part with a fractional polynomial web

# Basic parameters

# overall outside dimensions (mm)
modelX = 140 # TODO make larger once proofed out with prints
aspectRatio = 4.0/3 # apple ][ physical screen aspect ratio
modelY = modelX / aspectRatio
modelZ = 3

class FrameMode(StrEnum):
    NONE = auto()          # "none"
    RECTANGLE = auto()     # "rectangle"

#frameMode = FrameMode.NONE
frameMode = FrameMode.RECTANGLE
frameThickness = 2.0

# TODO consider non-rectangular frames such as circles, ellipses, etc.
# TODO consider doing a version where the Z-dimension of points is also
#      modulated (like I had long ago...)
# TODO consider doing a version where radius is dynamic (like I had long ago...)
# TODO consider separating the model gen from the points gen, so that a different
#      renderer (just as simple line plot, or a wire-frame, etc) could be used to
#      "preview" before the slow OCP model rendering.

polyLineThicknessXY = 0.8

polySides = 12.05
polyRadius = 150
maxPoints = 400
epsilon = math.pi/1000 # tolerance for "returned to start" detection

class BoundaryBehavior(StrEnum):
    JUSTCLIP = auto()  # "justclip"
    MODWRAP = auto()   # "modwrap"
    BOUNCE = auto()    # "bounce"
boundaryBehavior = BoundaryBehavior.MODWRAP

# Generate the points for the line segments
angle = 0.0
twoPi = 2 * math.pi
increment = twoPi / polySides
polyPoints = []
count = 0
while (count < maxPoints):
    count += 1
    x = (modelX / 2.0) + polyRadius * math.cos(angle)
    y = (modelY / 2.0) + polyRadius * math.sin(angle)
    if boundaryBehavior == BoundaryBehavior.MODWRAP:
        # Silly, but this was my applesoft logic... :)
        while (x < 0):
            x += modelX
        while (x > modelX):
            x -= modelX
        while (y < 0):
            y += modelY
        while (y > modelY):
            y -= modelY
    polyPoints.append([x,y])
    angle += increment
    if angle > twoPi:
        angle -= twoPi
    # if angle returns to start, stop generating before reaching maxPoints.
    if angle < epsilon or twoPi - angle < epsilon:
        print(f"Angle returned close enough to start: {angle}, stopping point generation after one more.")
        # do one last point generation to get that closing line done.
        count = maxPoints - 1

print(f"{len(polyPoints)} points generated")
# for debugging:
for p in polyPoints:
    print(f"    {p}")

with BuildPart() as part:
    polyPlane = Plane.XY

    # The web
    with BuildSketch(polyPlane) as polySk:
        # Unlike "simple" hplot drawing 2d lines between points, here we need to
        # make extrudable rectangles.
        r = polyLineThicknessXY / 2
        faces = []
        for p1, p2 in zip(polyPoints, polyPoints[1:]):
            v1, v2 = Vector(p1), Vector(p2)
            diff = v2 - v1
            if diff.length < 1e-6:
                continue

            unit = diff.normalized()
            perp = Vector(-unit.Y, unit.X) * r

            with BuildLine(mode=Mode.PRIVATE) as seg_line:
                Line(v1 + perp, v2 + perp)
                ThreePointArc(v2 + perp, v2 + unit * r, v2 - perp)
                Line(v2 - perp, v1 - perp)
                ThreePointArc(v1 - perp, v1 - unit * r, v1 + perp)

            faces.append(make_face(seg_line.wires(), mode=Mode.PRIVATE))

        # Single batch boolean union instead of N incremental unions
        if faces:
            add(faces)
            #clip at boundary
            with Locations((modelX / 2, modelY / 2)):
                Rectangle(modelX, modelY, mode=Mode.INTERSECT)
    extrude(polySk.sketch, amount=modelZ)

    # The frame
    if frameMode == FrameMode.RECTANGLE:
        with BuildSketch(polyPlane) as frameSk:
            with Locations((modelX / 2, modelY / 2)):
                Rectangle(modelX, modelY)
                Rectangle(modelX - 2 * frameThickness, modelY - 2 * frameThickness, mode=Mode.SUBTRACT)
        extrude(frameSk.sketch, amount=modelZ)


# For rapid debugging for now:
from ocp_vscode import show
show(part)

if __name__ == "__main__":
    filebase = f"{modelX}x{modelY}x{modelZ}_b{boundaryBehavior}_f{frameMode}{frameThickness}_l{polyLineThicknessXY}__p{polySides}_r{polyRadius}"
    print(f"attempting export of {filebase}")
    #export_step(part.part, f"renders/{filebase}.step")
    export_stl(part.part, f"renders/{filebase}.stl")
    print("export complete")