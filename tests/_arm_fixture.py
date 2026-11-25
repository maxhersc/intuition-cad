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
