"""The six questions, worded exactly as the model was trained on them (DimBench-RFQ). Changing a word here can
lower its accuracy."""
TAIL = " Give only the JSON inside <answer></answer>."

Q = {
    "read_title": ('Read the title block and the notes of this drawing. JSON: {"title": str, "drawing_no": str, '
                   '"revision": str, "material": str, "finish": str, "general_tolerance": str, "scale": str, '
                   '"mass": str, "roughness": str, "projection": "first" or "third"}. '
                   'Use null for any field that is not on the drawing.'),
    "read_dims": ("List every value printed on a dimension line of this drawing, exactly as printed, including Ø, "
                  "tolerances and fits. Leave out hole and thread callouts, notes and the title block. A value "
                  "printed twice is listed twice. JSON: a list of strings."),
    "read_callouts": ("List every line of text attached to a leader arrow on this drawing (hole, thread, groove and "
                      "chamfer callouts), exactly as printed, one string per line. JSON: a list of strings."),
    "extract_holes": ('List every group of identical holes on this part. JSON: a list of {"kind": "plain", "tapped", '
                      '"cbore" or "csink", "count": int, "dia": drilled or clearance diameter in mm (null for tapped '
                      'holes), "thread": e.g. "M8x1.25" or null, "depth": "THRU" or the depth in mm (thread depth for '
                      'tapped holes), "cbore_dia": mm or null, "cbore_depth": mm or null, "csk_dia": mm or null, '
                      '"fit": e.g. "H7" or null, "pcd": bolt circle diameter in mm or null}.'),
    "extract_envelope": ('Is this a prismatic (milled) or a turned part, and what stock envelope does it need? JSON: '
                         '{"type": "prismatic", "length": mm, "width": mm, "height": mm} or '
                         '{"type": "turned", "length": mm, "max_dia": mm}.'),
    "extract_profile": ('Describe the turned profile of this shaft. JSON: {"segments": [{"dia": mm, "length": mm, '
                        '"tol": fit or tolerance as printed, or null}] from left to right as drawn, "thread": '
                        '{"size": e.g. "M16x1.5", "length": mm, "end": "left" or "right"} or null, "groove": '
                        '{"width": mm, "dia": mm, "x": mm from the left end to the groove} or null, "cross_hole": '
                        '{"dia": mm, "x": mm from the left end to the hole centre} or null}.'),
}
DRAW = "This is a manufacturing drawing from a request for quotation."
