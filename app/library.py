"""The exercise and mobility library: pure data and lookups, no Flask, no database.

Content follows research/exercise-catalog.md and research/mobility.md. Names and
equipment stay in the catalog; this adds what the catalog doesn't hold. Levels
and untested swaps are our judgement, and the pages say so.
"""

LEVELS = {
    "start": "Start here",
    "learn": "Learn first",
    "experienced": "Experienced",
}
LEVEL_HELP = {
    "start": "Stable or easy to load lightly, and simple to stop.",
    "learn": "Needs balance, a hip hinge, or a spotter or safety bars when heavy.",
    "experienced": "Needs strength most beginners don't have yet, or care when heavy.",
}


# A slot is one movement for the muscle: its members replace each other. Two slots
# means the muscle needs both, so neither is offered as a swap for the other.
def _muscle(key, name, slots, note, sources=(), add_ons=(), ranked=True):
    return {"key": key, "name": name, "slots": slots, "add_ons": add_ons, "note": note, "sources": sources, "ranked": ranked}


MUSCLES = [
    _muscle(
        "quads", "Quads", [["back_squat", "leg_press", "goblet_squat", "walking_lunge"]],
        "Squats and leg press didn't grow one of the four quad muscles in studies; leg extensions did. "
        "So leg extension is an extra, not a full replacement.",
        ("Kubo 2019", "Kinoshita 2026"), add_ons=["leg_extension"],
    ),
    _muscle(
        "hamstrings", "Hamstrings", [["romanian_deadlift"], ["seated_leg_curl", "lying_leg_curl", "nordic_curl"]],
        "Bending at the hip and bending the knee grow different hamstring muscles, so it's worth doing one of each. "
        "Squats didn't grow them.",
        ("Morin 2025", "Maeo 2021", "Kubo 2019"),
    ),
    _muscle(
        "glutes", "Glutes", [["hip_thrust", "back_squat", "glute_bridge", "dumbbell_step_up"]],
        "Squats and hip thrusts grew the glutes about the same, so nobody needs both.",
        ("Plotkin 2023", "Kubo 2019"),
    ),
    _muscle(
        "calves", "Calves", [["calf_raise", "leg_press_calf_press"]],
        "Standing raises grew the calves more than seated ones.",
        ("Kinoshita 2023",), add_ons=["seated_calf_raise"],
    ),
    _muscle(
        "chest", "Chest", [["bench_press", "dumbbell_bench_press", "push_up", "machine_chest_press"]],
        "Push-ups matched a light bench press for growth. Incline pressing adds more for the upper chest.",
        ("Kikuchi 2017", "Chaves 2020"), add_ons=["incline_dumbbell_press"],
    ),
    _muscle(
        "back", "Back", [["pull_up", "lat_pulldown"], ["barbell_row", "dumbbell_row", "seated_cable_row"]],
        "One pull from above and one row cover the back. No growth study comparing pull-ups with pulldowns was found.",
        ("ACSM 2026",),
    ),
    _muscle(
        "lower_back", "Lower back", [["deadlift", "back_extension"]],
        "Squats, rows and Romanian deadlifts already work it. We haven't looked up growth studies for this muscle.",
    ),
    _muscle(
        "shoulders", "Shoulders, front and side", [["overhead_press", "dumbbell_shoulder_press", "machine_shoulder_press"]],
        "Presses work the front most. For the side, dumbbell and cable lateral raises gave similar growth.",
        ("Larsen 2025",), add_ons=["lateral_raise"],
    ),
    _muscle(
        "rear_shoulders", "Shoulders, rear", [["face_pull", "rear_delt_raise"]],
        "Rows work it too. We haven't looked up growth studies for this muscle.",
    ),
    _muscle(
        "biceps", "Biceps", [["dumbbell_curl", "cable_curl", "barbell_curl"]],
        "Curls grew the front of the arm about twice as much as rows did, in one small study.",
        ("Mannarino 2021",),
    ),
    _muscle(
        "triceps", "Triceps", [["overhead_triceps_extension", "triceps_pushdown", "dips", "close_grip_bench_press"]],
        "Extensions with the arm overhead grew the triceps more than with the arm down.",
        ("Maeo 2023",),
    ),
    _muscle(
        "abs", "Abs and trunk", [["plank", "dead_bug", "crunch", "cable_crunch", "hanging_knee_raise", "side_plank"]],
        "No good study of what grows the abs best was found, so these are equal choices. "
        "Squats and other free-weight lifts make the trunk work hard too.",
        ("Oliva-Lozano 2020",), ranked=False,
    ),
]

MOBILITY = {
    "note": "Stretching makes you more flexible. It has not been shown to prevent injuries, reduce soreness or fix posture. "
    "About five minutes on one or two tight areas is enough, and lifting with weights improves flexibility too.",
    "sources": ("Ingram 2025", "Afonso 2026", "Afonso 2021", "Warneke 2025", "Alizadeh 2023"),
    "groups": [
        {"name": "Before a run or lifting", "help": "Moving, about a minute per muscle",
         "slugs": ["leg_swings", "lunge_twist", "ankle_mobility", "hip_mobility", "thoracic_rotation"]},
        {"name": "Any other time", "help": "Still, 30 to 60 seconds, repeated",
         "slugs": ["calf_stretch", "hamstring_stretch", "hip_flexor_stretch", "figure_four_stretch", "doorway_chest_stretch"]},
    ],
}


def _detail(level, works, how, picture=True, picture_note=None):
    return {"level": level, "works": works, "how": how, "picture": picture, "picture_note": picture_note}


DETAILS = {
    "back_squat": _detail("learn", "Quads, glutes, inner thigh", "Bar across the upper back, feet about shoulder width. Sit down between your hips, then stand up."),
    "leg_press": _detail("start", "Quads, glutes, inner thigh", "Feet flat on the platform. Bend the knees towards you under control, then push away without locking them hard."),
    "goblet_squat": _detail("start", "Quads, glutes", "Hold one dumbbell upright against your chest. Squat down, then stand up.",
                            picture_note="The drawing holds two dumbbells at the sides; hold one at your chest instead."),
    "walking_lunge": _detail("learn", "Quads, glutes", "Step forward and lower the back knee towards the floor, then step through into the next one.",
                             picture_note="The drawing shows a lunge on the spot; the movement is the same."),
    "leg_extension": _detail("start", "Quads", "Sit with the pad above your ankles. Straighten the knees, then lower slowly."),
    "romanian_deadlift": _detail("learn", "Hamstrings, glutes, lower back", "Stand holding the weight. Push your hips back with a flat back and soft knees until the hamstrings pull, then stand tall."),
    "seated_leg_curl": _detail("start", "Hamstrings", "Sit with the pad behind your ankles. Pull your heels under you, then return slowly."),
    "lying_leg_curl": _detail("start", "Hamstrings", "Lie face down with the pad above your heels. Curl your heels towards you, then lower slowly."),
    "nordic_curl": _detail("experienced", "Hamstrings", "Kneel with your feet held down. Lower your body forward as slowly as you can, then push back up with your hands.", picture=False),
    "hip_thrust": _detail("learn", "Glutes, hamstrings", "Upper back on a bench, bar over your hips. Lift your hips until your body is level, then lower.", picture=False),
    "glute_bridge": _detail("start", "Glutes, hamstrings", "Lie on your back with knees bent. Lift your hips until your body is straight, then lower.", picture=False),
    "dumbbell_step_up": _detail("start", "Quads, glutes", "Put one foot flat on a box and stand up on it, then step down with control."),
    "calf_raise": _detail("start", "Calves", "Rise onto your toes with straight knees, pause, then lower your heels as far as they go."),
    "leg_press_calf_press": _detail("start", "Calves", "Balls of your feet on the edge of the leg press platform. Push with your toes, then let them come back."),
    "seated_calf_raise": _detail("start", "Calves", "Sit with the pad on your thighs. Lift your heels, pause, then lower them."),
    "bench_press": _detail("learn", "Chest, triceps, front shoulder", "Lie on the bench and lower the bar to your chest, then press it up. Use a spotter or safety bars when it's heavy."),
    "dumbbell_bench_press": _detail("learn", "Chest, triceps, front shoulder", "Lie on the bench with a dumbbell in each hand. Lower them beside your chest, then press up."),
    "push_up": _detail("start", "Chest, triceps, front shoulder", "Hands under your shoulders, body straight. Lower your chest to the floor, then push up. Raise your hands on a bench to make it easier."),
    "machine_chest_press": _detail("start", "Chest, triceps, front shoulder", "Sit with the handles at chest height. Push forward, then return slowly."),
    "incline_dumbbell_press": _detail("learn", "Upper chest, front shoulder, triceps", "Set the bench at a slope. Lower the dumbbells beside your upper chest, then press up."),
    "pull_up": _detail("experienced", "Back, biceps", "Hang from the bar and pull until your chin is over it, then lower all the way."),
    "lat_pulldown": _detail("start", "Back, biceps", "Sit with your thighs held down. Pull the bar to your upper chest, then let it rise slowly.",
                            picture_note="The drawing uses a narrow handle; a wide bar works the same way."),
    "barbell_row": _detail("learn", "Back, biceps, lower back, rear shoulder", "Lean forward from the hips with a flat back. Pull the bar to your stomach, then lower it.",
                           picture_note="The drawing uses an underhand grip; overhand works the same way."),
    "dumbbell_row": _detail("start", "Back, biceps, rear shoulder", "One hand and knee on a bench. Pull the dumbbell to your hip, then lower it.", picture=False),
    "seated_cable_row": _detail("start", "Back, biceps, rear shoulder", "Sit tall and pull the handle to your stomach, then let your arms straighten."),
    "deadlift": _detail("experienced", "Lower back, glutes, hamstrings, upper back", "Bar over your feet, flat back. Push the floor away and stand up, then lower the bar the same way."),
    "back_extension": _detail("start", "Lower back, glutes, hamstrings", "Hips on the pad, feet held. Lower your body, then lift until it is straight, not further.",
                              picture_note="The drawing leans back past straight; stop when your body is level."),
    "overhead_press": _detail("learn", "Shoulders, triceps", "Start with the bar at your collarbones. Press it overhead, then lower it.", picture=False),
    "dumbbell_shoulder_press": _detail("start", "Shoulders, triceps", "Dumbbells at shoulder height. Press them overhead, then lower.",
                                       picture_note="The drawing shows one arm; both together is fine."),
    "machine_shoulder_press": _detail("start", "Shoulders, triceps", "Sit with the handles at shoulder height. Push up, then lower slowly.", picture=False),
    "lateral_raise": _detail("start", "Side of the shoulder", "Lift the dumbbells out to your sides up to shoulder height, then lower slowly. A cable works the same way."),
    "face_pull": _detail("start", "Rear shoulder, upper back", "Set the cable at face height. Pull the rope towards your face with your elbows wide, then return.", picture=False),
    "rear_delt_raise": _detail("start", "Rear shoulder, upper back", "Bend forward from the hips. Lift the dumbbells out to your sides, then lower.",
                               picture_note="The drawing rests the head on a bench; that part is optional."),
    "dumbbell_curl": _detail("start", "Biceps, forearms", "Elbows by your sides. Curl the dumbbells up, then lower all the way."),
    "cable_curl": _detail("start", "Biceps, forearms", "Stand facing a low cable. Curl the handle up with still elbows, then lower."),
    "barbell_curl": _detail("start", "Biceps, forearms", "Hold the bar with palms up. Curl it without swinging, then lower."),
    "overhead_triceps_extension": _detail("start", "Triceps", "Hold a dumbbell overhead with both hands. Bend your elbows to lower it behind your head, then straighten."),
    "triceps_pushdown": _detail("start", "Triceps", "Elbows by your sides. Push the handle down until your arms are straight, then return."),
    "dips": _detail("experienced", "Triceps, chest, front shoulder", "Hold yourself up on two bars. Lower until your elbows are bent, then push up."),
    "close_grip_bench_press": _detail("learn", "Triceps, chest", "A bench press with your hands about shoulder width and elbows close. Use a spotter or safety bars when it's heavy."),
    "plank": _detail("start", "Abs", "Rest on your forearms and toes with your body straight, and hold.", picture=False),
    "dead_bug": _detail("start", "Abs", "Lie on your back, arms up, knees bent. Lower the opposite arm and leg without arching your back, then switch.", picture=False),
    "crunch": _detail("start", "Abs", "Lie on your back with knees bent. Curl your shoulders off the floor, then lower."),
    "cable_crunch": _detail("learn", "Abs", "Hold the rope beside your head. Curl your ribs towards your hips, then come back up."),
    "hanging_knee_raise": _detail("learn", "Abs, grip", "Hang from a bar and lift your knees towards your chest without swinging, then lower.", picture=False),
    "side_plank": _detail("start", "Side of the trunk", "Rest on one forearm with your body straight, and hold. Then change sides."),
    "kettlebell_swing": _detail("learn", "Glutes, hamstrings, back", "Push your hips back, then drive them forward to swing the kettlebell to chest height. The arms only guide it.", picture=False),
    "leg_swings": _detail("start", "Hips, hamstrings", "Hold on to something and swing one leg forward and back, then side to side. Change legs.", picture=False),
    "lunge_twist": _detail("start", "Hips, upper back", "Step into a lunge and turn your upper body towards the front leg. Come back and step into the next one.", picture=False),
    "ankle_mobility": _detail("start", "Ankles", "Face a wall with one foot a few centimetres away. Move your knee towards the wall with the heel down, and rock back and forth.", picture=False),
    "hip_mobility": _detail("start", "Hips", "Move each hip slowly through circles, deep squats and lunges, without holding any of them.", picture=False),
    "thoracic_rotation": _detail("start", "Upper back", "On hands and knees, one hand behind your head. Turn that elbow up to the ceiling, then down. Change sides.", picture=False),
    "calf_stretch": _detail("start", "Calves", "Hands on a wall, one leg straight behind you with the heel down. Lean in until you feel a mild pull.", picture=False),
    "hamstring_stretch": _detail("start", "Back of the thigh", "Lie on your back with a band around one foot. Raise that leg until you feel a mild pull.", picture=False),
    "hip_flexor_stretch": _detail("start", "Front of the hip", "Kneel on one knee and move your hips forward, body tall, until you feel a mild pull in front of the back hip.", picture=False),
    "figure_four_stretch": _detail("start", "Glutes", "Lie on your back, one ankle over the other knee. Pull that thigh towards you until you feel a mild pull.", picture=False),
    "doorway_chest_stretch": _detail("start", "Chest, shoulders", "Forearms on the sides of a doorway. Lean forward until you feel a mild pull across your chest.", picture=False),
}


def muscle(key):
    return next((m for m in MUSCLES if m["key"] == key), None)


def exercise_slugs(muscle):
    return [slug for slot in muscle["slots"] for slug in slot] + list(muscle["add_ons"])


def muscles_of(slug):
    return [m for m in MUSCLES if slug in exercise_slugs(m)]


def is_mobility(slug):
    return any(slug in group["slugs"] for group in MOBILITY["groups"])


def swaps_for(slug):
    """What trains the same movement, best first; nothing for an add-on or a movement without a twin."""
    slots = [slot for m in MUSCLES for slot in m["slots"] if slug in slot]
    # A squat is a main exercise for the quads and a swap for the glutes: the main role decides.
    slots.sort(key=lambda slot: slot[0] != slug)
    return [s for s in slots[0] if s != slug] if slots else []
