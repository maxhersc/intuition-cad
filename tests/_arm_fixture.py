"""A two-link arm whose every number can be worked out by hand.

Used by the machine-testing modules (`test_kernel_mechanics`, and the ones for
statics and sweeps), so they all stand on the same arm.

    Base   steel box 40 x 40 x 20, x and y from -20 to 20, z from 0 to 20.
           GROUNDED part `BasePart`. 251.2 g, centre (0, 0, 10).
    Link1  steel bar 100 x 10 x 10: x 0..100, y -5..5, z 20..30. 78.5 g,
           centre (50, 0, 25). Part `Link1Part`; its joint `Shoulder` is a
           revolute about +y through (0, 0, 25), so a positive value pitches
           the arm DOWN (right-handed about +y turns +x toward -z).
    Link2  steel bar 80 x 10 x 10: x 100..180, same y and z. 62.8 g, centre
           (140, 0, 25). Part `Link2Part`; joint `Elbow`, revolute about +y
           through (100, 0, 25), relative to Link1Part.

Steel is 7.85 g/cm3 in the kernel's table (`ops.MATERIALS`), so the masses
above are volume x 7.85 / 1000.
"""

ARM = """
add_body('Base', Part.makeBox(40, 40, 20, V(-20, -20, 0)))
add_body('Link1', Part.makeBox(100, 10, 10, V(0, -5, 20)))
add_body('Link2', Part.makeBox(80, 10, 10, V(100, -5, 20)))
ops.set_material('steel')
ops.make_component(component_name='BasePart', body_names='Base', grounded='yes')
ops.make_component(component_name='Link1Part', body_names='Link1')
ops.make_component(component_name='Link2Part', body_names='Link2')
ops.joint(joint_name='Shoulder', component_one='Link1Part',
          component_two='BasePart', motion='revolute', origin_x_mm=0,
          origin_y_mm=0, origin_z_mm=25, axis='y')
ops.joint(joint_name='Elbow', component_one='Link2Part',
          component_two='Link1Part', motion='revolute', origin_x_mm=100,
          origin_y_mm=0, origin_z_mm=25, axis='y')
"""

#: Masses in grams and centres in mm, at the as-built pose.
M_BASE, M_LINK1, M_LINK2 = 251.2, 78.5, 62.8
C_BASE, C_LINK1, C_LINK2 = (0, 0, 10), (50, 0, 25), (140, 0, 25)


#: A bar that swings into a post, for the sweep tests. Every number is chosen
#: so the first contact can be worked out by trigonometry.
#:
#:   Bar   steel 100 x 10 x 10: x 0..100, y -5..5, z -5..5, hinged at the origin
#:         about +z (joint `Swing`, limits -90..90): a positive angle turns it
#:         toward +y.
#:   Post  fixed, x 60..70, y 20..30, z -10..10, filed with Base in `FramePart`
#:         (grounded). Base is a slab far below the bar.
#:
#: The post's corner (70, 20) is the first thing the bar's +y edge meets. That
#: corner is 72.8011 mm from the hinge at 15.9454 degrees from +x, the edge is
#: 5 mm off the bar's axis: contact when 15.9454 - theta = asin(5 / 72.8011),
#: theta = 15.9454 - 3.9383 = 12.0071 degrees. Turning the other way (-y) the
#: bar never meets it.
GATE = """
add_body('Base', Part.makeBox(40, 40, 10, V(-20, -20, -60)))
add_body('Post', Part.makeBox(10, 10, 20, V(60, 20, -10)))
add_body('Bar', Part.makeBox(100, 10, 10, V(0, -5, -5)))
ops.set_material('steel')
ops.make_component(component_name='FramePart', body_names='Base,Post', grounded='yes')
ops.make_component(component_name='BarPart', body_names='Bar')
ops.joint(joint_name='Swing', component_one='BarPart', component_two='FramePart',
          motion='revolute', origin_x_mm=0, origin_y_mm=0, origin_z_mm=0, axis='z')
ops.joint_limit(joint_name='Swing', min_angle_deg=-90, max_angle_deg=90)
"""
GATE_ONSET_DEG = 12.0071
