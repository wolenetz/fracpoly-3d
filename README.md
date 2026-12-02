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
lost in a freshman-year college hard disk failure, this project recreates the core concept
for 3D-printable model generation.

Starting with a simple program that generated $N$-sided 2D polygons, I made two small tweaks:

- **Non-integral sides:** Allowing fractional side counts (for example, a 3.5-sided polygon adjusts the interior angle between adjacent edges to $\pi / 3.5$).
- **Boundary behavior:** Allowing the radius to exceed the screen boundaries, with two overflow modes: **bounce** (reflect off the edge) or **wrap** (wrap around to the opposite side).

This repository recreates that algorithm as a 3D-printable parametric solid model generator using `build123d`.

## Examples:
- 1.925 sides (resulting in 78 web points) "modwrap"-ed into a rectangle, then clipped and framed with ellipse:
  
    <img width="480" height="286" alt="OCP_vscode screenshot" src="https://github.com/user-attachments/assets/21534d95-3562-4fcf-acea-6a6472860ff2" />

- 3D print of earlier prototype:
  
    <img width="480" height="270" alt="PLA Core One print" src="https://github.com/user-attachments/assets/ec55a1bc-28ae-4c51-9201-5b02d8396363" />

