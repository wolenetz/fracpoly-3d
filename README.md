# fracpoly-3d (aka apple2-polystar, non-int-gon, or hplot-3d)

An attempt at recreating a non-integral polygon generator from my childhood.
Instead of targeting `Apple ][`+/e/c or `IBM PC` displays, the output is a framed, 3D-printable model.

The model generator is fully parametric, enabling exploration and discovery of interesting geometric results.

## Idea

While teaching myself trigonometry in about 5th or 6th grade, I found a program snippet
that drew polygons on `Apple ][` computers using HGR (hi-res graphics).
I wrote my own version and morphed it over time. At one point, I even used it to generate
3D line plots with animated rotation on an old IBM PC clone equipped with a Hercules graphics
card. While much of my original source code for this and many other personal projects was
lost, this project reimagines the core concept for 3D-printable model generation, or maybe
asset generation for 3d virtual spaces, or maybe a web page where users could explore some
of these creations interactively, or... you get it, this is very loosely targeted, mostly
for nostalgia and open-ended art and exploration.

Starting with a simple program that generated $N$-sided 2D polygons, I made two small tweaks:

- **Non-integral sides:** Allowed fractional or irrational side counts (for example, a 3.5-sided polygon adjusts the interior angle from the center between one point and the next to $2 * \pi / 3.5$).
- **Boundary behavior:** Allowed the radius to exceed the "screen" boundaries, with various overflow modes:
  - **modwrap** (adjust out-of-bounds points to be within bounds, modulo those bounds, and connect points without necessarily tracing to the bounds first)
  - **bounce** (reflect off the bounds, tracing the path across zero or more such bounces for a distance matching the remainder of the original segment length)
  - **thruwrap** (wrap around, tracing the path)

This repository recreates and extends that algorithm, currently as a 3D-printable parametric solid model generator using `build123d`, plus `ocp_vscode` for visualization and development.

Further work-in-progress remains to handle some of those boundary behaviors, extending point generation into 3d space, with 3d surface boundaries like rectangular cuboids, ellipsoids, tori, etc. Some of this may not be as suited for 3d-printable models due to the extreme amounts of support necessary for sparse, thin segments -- I have some ideas how to approach that which I hope to get to someday: lost wax/PLA casting, modulated line cross-section shape and size,...  3d point generation extension could be simple z-modulation like $sin(curPolygonAngle*K)$, or more complex like rotating the sketch plane about a torus while connecting points within or across the planes, etc.)

My previous approaches did some of this (except for the non-rectangular cuboid and non-mod-wrap boundary behaviors), and also had dynamic radius, 3d-rotation animation of the resulting wireframes, and dynamic continuous point/line generation during animation while removing older lines.

## Examples:
- 1.925 sides (resulting in 78 web points) "modwrap"-ed into a rectangle, then clipped and framed with an ellipse, extruded simply up from the XY plane.
  
    <img width="480" height="286" alt="OCP_vscode screenshot" src="https://github.com/user-attachments/assets/21534d95-3562-4fcf-acea-6a6472860ff2" />

- 3D print of an earlier prototype:
  
    <img width="480" height="270" alt="PLA Core One print" src="https://github.com/user-attachments/assets/ec55a1bc-28ae-4c51-9201-5b02d8396363" />

