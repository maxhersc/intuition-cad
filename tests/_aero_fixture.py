"""A plate with four motor places, for the thrust queries.

    Plate   steel 100 x 100 x 2, x and y -50..50, z 0..2: 157 g, centre (0, 0, 1).
            GROUNDED part `Frame`.
    Pod     steel 4 mm cube at x 60..64, y -2..2, z 0..4 (0.5024 g), part `PodPart`
            on joint `Tilt`, a revolute about +y through (62, 0, 2).
"""

PLATE = """
add_body('Plate', Part.makeBox(100, 100, 2, V(-50, -50, 0)))
ops.set_material('steel')
"""

POD = PLATE + """
add_body('Pod', Part.makeBox(4, 4, 4, V(60, -2, 0)))
ops.set_material('steel', body_names='Pod')
ops.make_component(component_name='Frame', body_names='Plate', grounded='yes')
ops.make_component(component_name='PodPart', body_names='Pod')
ops.joint(joint_name='Tilt', component_one='PodPart', component_two='Frame',
          motion='revolute', origin_x_mm=62, origin_y_mm=0, origin_z_mm=2, axis='y')
"""

M_PLATE, M_POD = 157.0, 0.5024

TABLE = {"rows": [{"throttle": 0, "thrust_g": 0, "current_a": 0},
                  {"throttle": 50, "thrust_g": 50, "current_a": 2},
                  {"throttle": 100, "thrust_g": 150, "current_a": 8}],
         "source": "datasheet: test table", "voltage_v": 11.1, "disc_diameter_mm": 127}

CORNERS = [{"name": f"m{n}", "body": "Plate", "at": [x, y, 2], "axis": [0, 0, 1]}
           for n, (x, y) in enumerate(((45, 45), (-45, 45), (-45, -45), (45, -45)), 1)]
