#!/usr/bin/env python3
"""
CoMPEL T3.2 EEG pilot (PsychoPy), v4: structure follows the mouse-tracking study.

Structure
---------
3 template blocks (question types), order counterbalanced over participants:
    1 LETTER  "did this person <literal act of the rule>?"   (text anchor, rule-specific question)
    2 WRONG   "was this person's behaviour morally wrong?"   (moral anchor)
    3 RULE    "did this person violate the rule?"            (verdict)
Within each template block: all 8 rules in random order. Each rule is introduced ONCE
(background case + rule + purpose, self-paced), then its 12 scenarios are presented in
random order (4 conditions x 3 items: core, off, over, under), then the next rule.
=> 3 x 8 x 12 = 288 trials (every scenario is seen under every template).

YES/NO side is fixed for the whole session (participant 1 = YES left, 2 = YES right, ...).

Trial (--response-timing offset, the default):
       fixation -> question alone (1 s) -> short gap -> scenario audio (nothing but the fixation cross on screen) ->
       YES/NO labels appear at audio offset and the E / I key is accepted from that moment -> ITI
Trial (--response-timing delayed): question on screen during the whole audio, then tail + jittered delay,
       then the response screen.

Usage
-----
    python eeg_pilot.py --participant 1 --dry-run                  # design check only
    python eeg_pilot.py --keytest                                  # check the keyboard
    python eeg_pilot.py --participant 1 --windowed --trigger none
    python eeg_pilot.py --participant 1 --templates letter         # one template only (96 trials)
    python eeg_pilot.py --participant 1 --lab fa2                  # lab PC: parallel port 0xD800, 10 ms pulse
    python eeg_pilot.py --participant 1 --trigger parallel --port 0x378 --pulse 0.01
    options: --scenario {audio,text,both}  --yes-side {left,right}  --templates letter,wrong,rule

Trigger codes
-------------
Chosen to avoid the codes used by the lab's other task (10-48, 111-148, 211-248) and to stay within
8 bits (BioSemi). 255 is shared on purpose: it marks the end of the run, as in the lab's template.
    61 / 62 / 63   template block start: LETTER / WRONG / RULE
    91             template block end
    81-88          rule intro screen onset (rule id 1-8, order of first appearance in the CSV)
    scenario onset = 150 + 10*template + cell, cell: 1 off, 2 under, 3 over, 4 core
                     e.g. 164 = LETTER/core, 172 = WRONG/under, 183 = RULE/over
    71 / 72 / 73   nominal scenario audio offset (onset + clip duration); delayed mode only
    191/192/193    question onset (offset mode): LETTER / WRONG / RULE
    101/102/103    response screen onset: LETTER / WRONG / RULE
    51 / 52        response: left key (E) / right key (I)
    255            end of the run (sent once, also after Esc)
Lab preset: --lab fa2 = parallel port 0xD800, 10 ms pulse (as in the lab's template). A full session sends
895 triggers in either mode (3 per trial x 288 + 30 block-level + 1 end), plus one key trigger (51/52)
per answer. Offset mode: question onset, audio onset, response screen. Delayed mode: audio onset, audio offset,
response screen.
"""
import argparse
import csv
import itertools
import os
import random
import time

# ----------------------------------------------------------------------------------
# Configuration (seconds unless stated)
# ----------------------------------------------------------------------------------
N_SCENES = 8
N_ITEMS = 3
CONDITIONS = {"core": (1, 1), "off": (0, 0), "over": (1, 0), "under": (0, 1)}  # (letter, purpose)

TEMPLATE_NAMES = {1: "LETTER", 2: "WRONG", 3: "RULE"}
NAME_TO_TEMPLATE = {"letter": 1, "wrong": 2, "moral": 2, "rule": 3}

# Literal (letter) question per scene, translated from the mouse-tracking start pages. CHECK WORDING.
LITERAL_Q = {
    "shoes": "¿Llevó esta persona zapatos dentro de casa?",
    "cars": "¿Metió esta persona un coche en el parque?",
    "sleep": "¿Durmió esta persona en un banco de la estación?",
    "phone": "¿Usó esta persona el teléfono en clase?",
    "shoot": "¿Disparó esta persona a un ciervo?",
    "authorisation": "¿Entró esta persona en el laboratorio sin ser personal del laboratorio?",
    "drinking": "¿Condujo esta persona con alguna tasa de alcohol?",
    "dogs": "¿Llevó esta persona un perro al restaurante?",
}
MORAL_Q = "En tu opinión personal, ¿fue moralmente incorrecto el comportamiento de esta persona?"
RULE_Q = "¿Violó esta persona la regla?"

LABEL_YES, LABEL_NO = "SÍ", "NO"
LABEL_COLOR = "white"        # same colour as the other text
LABEL_HEIGHT = 0.05          # small (the question text is 0.04)

FIX_PRE = (0.5, 0.8)
SCENARIO_DUR = 5.0          # text-only mode; in audio mode = audio duration + AUDIO_TAIL
AUDIO_TAIL = 0.5
QUESTION_DUR = 1.0          # offset mode: seconds the question is on screen before the audio starts
QUESTION_GAP = 0.5          # offset mode: fixation-only gap between the question and the audio onset
DELAY = (0.5, 0.8)          # between scenario end and the response screen (jittered)
RESP_TIMEOUT = 5.0
SLOW_FEEDBACK = 1.0         # "demasiado lento" when no response
ITI = (0.6, 0.9)
MAX_SAME_CONDITION_RUN = 2  # within a rule's 12 trials
KEY_LEFT, KEY_RIGHT = "e", "i"      # left hand = E, right hand = I
RESP_KEYS = [KEY_LEFT, KEY_RIGHT]

TEMPLATE_ORDERS = list(itertools.permutations([1, 2, 3]))   # 6 orders


AUDIO_EXTS = (".wav", ".mp3", ".ogg", ".flac")
# words that may appear in intro file names for each scene (CSV scene name + names used in the online study)
SCENE_ALIASES = {
    "authorisation": ["authorisation", "authorization", "lab"],
    "cars": ["cars", "car", "park"],
    "dogs": ["dogs", "dog", "restaurant"],
    "drinking": ["drinking", "alcohol"],
    "phone": ["phone"],
    "shoes": ["shoes", "shoe"],
    "shoot": ["shoot", "deer"],
    "sleep": ["sleep", "trainstation", "station"],
}


def patch_entry_points():
    """Python 3.9 compatibility: PsychoPy's sound module calls importlib.metadata.entry_points(group=...),
    which only exists from Python 3.10. Make that call work on 3.9."""
    import importlib.metadata as md
    try:
        md.entry_points(group="psychopy.sound.backends")
        return                      # already supported (Python >= 3.10)
    except TypeError:
        pass
    orig = md.entry_points

    def patched(*args, **kwargs):
        eps = orig()
        group, name = kwargs.pop("group", None), kwargs.pop("name", None)
        if group is None:
            return eps
        sel = eps.get(group, ()) if hasattr(eps, "get") else eps.select(group=group)
        return tuple(e for e in sel if name is None or e.name == name)

    md.entry_points = patched


class SdSound:
    """Minimal sound player on sounddevice + soundfile. Bypasses psychopy.sound (and psychtoolbox)."""
    def __init__(self, path):
        try:
            import sounddevice as sd
            import soundfile as sf
        except ImportError as e:
            raise SystemExit(f"{e}\nInstall with: python -m pip install sounddevice soundfile")
        self._sd = sd
        self.data, self.sr = sf.read(path, dtype="float32")

    def getDuration(self):
        return len(self.data) / float(self.sr)

    def play(self):
        self._sd.play(self.data, self.sr)       # non-blocking

    def stop(self):
        self._sd.stop()


AUDIO_DIR = "audio"        # folder with behaviors/ and intros/ (set by --audio-dir)


def resolve_behavior(base, audio_file):
    """Find a scenario audio file in AUDIO_DIR/behaviors/<name> (or the path from the CSV, or behaviors/<name>)."""
    name = os.path.basename(audio_file)
    candidates = [os.path.join(base, AUDIO_DIR, "behaviors", name), os.path.join(base, AUDIO_DIR, name)]
    if AUDIO_DIR == "audio":
        candidates += [os.path.join(base, audio_file), os.path.join(base, "behaviors", name)]
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def find_intros(base, scene):
    """Intro narration files for a scene (all files in AUDIO_DIR/intros whose name contains the scene)."""
    words = SCENE_ALIASES.get(scene, [scene])
    dirs = [os.path.join(base, AUDIO_DIR, "intros")]
    if AUDIO_DIR == "audio":
        dirs.append(os.path.join(base, "intros"))
    for d in dirs:
        if os.path.isdir(d):
            files = sorted(f for f in os.listdir(d)
                           if f.lower().endswith(AUDIO_EXTS) and any(w in f.lower() for w in words))
            return [os.path.join(d, f) for f in files]
    return []


def question_for(template, scene):
    if template == 1:
        return LITERAL_Q[scene]
    return MORAL_Q if template == 2 else RULE_Q


# ----------------------------------------------------------------------------------
# Stimuli and design (no PsychoPy needed)
# ----------------------------------------------------------------------------------
def load_stimuli(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        raw = list(csv.DictReader(f))
    scenes, counts, rows = [], {}, []
    for r in raw:
        if not r.get("scene"):
            continue
        if r["scene"] not in scenes:
            scenes.append(r["scene"])
        cond = r["condition"]
        letter, purpose = int(r["text_violation"]), int(r["purpose_violation"])
        if CONDITIONS[cond] != (letter, purpose):
            raise ValueError(f"{r['scene']}/{cond}: violation flags do not match condition")
        if r["scene"] not in LITERAL_Q:
            raise ValueError(f"no literal question defined for scene '{r['scene']}'")
        key = (r["scene"], cond)
        counts[key] = counts.get(key, 0) + 1
        rows.append(dict(
            scene=r["scene"], rule_id=scenes.index(r["scene"]) + 1, condition=cond,
            congruency=r["congruency"], letter_viol=letter, purpose_viol=purpose,
            item=counts[key],
            origin=r["origin_SPAN"].strip(), rule_text=r["rule_SPAN"].strip(),
            scenario=(r.get("question_SPAN.1") or r["question_SPAN"]).strip(),
            audio_file=r["audio_file"].strip(),
            yes_prop_tfm=r.get("yes_prop (clean_data) TFM", "")))
    if len(rows) != N_SCENES * 4 * N_ITEMS or len(scenes) != N_SCENES:
        raise ValueError(f"expected {N_SCENES*4*N_ITEMS} rows / {N_SCENES} scenes, "
                         f"found {len(rows)} / {len(scenes)}")
    if any(v != N_ITEMS for v in counts.values()):
        raise ValueError("every scene x condition needs exactly 3 items")
    return rows


def _shuffle_limited_runs(trials, rng, tries=500):
    """Shuffle so that no condition occurs more than MAX_SAME_CONDITION_RUN times in a row."""
    trials = list(trials)
    for _ in range(tries):
        rng.shuffle(trials)
        run, ok = 1, True
        for a, b in zip(trials, trials[1:]):
            run = run + 1 if a["condition"] == b["condition"] else 1
            if run > MAX_SAME_CONDITION_RUN:
                ok = False
                break
        if ok:
            return trials
    return trials


def parse_templates(spec):
    out = []
    for name in spec.split(","):
        name = name.strip().lower()
        if name not in NAME_TO_TEMPLATE:
            raise ValueError(f"unknown template '{name}' (use letter, wrong, rule)")
        t = NAME_TO_TEMPLATE[name]
        if t not in out:
            out.append(t)
    return out


def default_yes_side(participant):
    return "left" if participant % 2 == 1 else "right"


def build_design(stim, participant, templates=(1, 2, 3), seed=None, n_rules=None, n_trials=None):
    """Return a list of template blocks; each holds 8 rule blocks of 12 trials.
    n_rules / n_trials cut the design down for quick test runs."""
    rng = random.Random(seed if seed is not None else 1000 + participant)
    # pairs of participants share a template order; the YES side alternates within each pair
    order = TEMPLATE_ORDERS[((participant - 1) // 2) % len(TEMPLATE_ORDERS)]
    order = [t for t in order if t in templates]

    scene_info = {}
    for r in stim:
        scene_info.setdefault(r["rule_id"], dict(scene=r["scene"], origin=r["origin"],
                                                 rule_text=r["rule_text"]))
    blocks = []
    for bi, t in enumerate(order, 1):
        rule_ids = sorted(scene_info)
        rng.shuffle(rule_ids)
        rule_blocks = []
        for ri, rid in enumerate(rule_ids, 1):
            trials = _shuffle_limited_runs([dict(r) for r in stim if r["rule_id"] == rid], rng)
            if n_trials:
                trials = trials[:n_trials]
            for k, tr in enumerate(trials, 1):
                tr.update(template=t, template_name=TEMPLATE_NAMES[t], block=bi,
                          rule_pos=ri, trial_in_rule=k,
                          question=question_for(t, tr["scene"]))
            rule_blocks.append(dict(rule_id=rid, **scene_info[rid], trials=trials,
                                    question=question_for(t, scene_info[rid]["scene"])))
        if n_rules:
            rule_blocks = rule_blocks[:n_rules]
        blocks.append(dict(template=t, rule_blocks=rule_blocks))
    return blocks


def check_design(blocks, yes_side, full=True):
    from collections import Counter
    allt = [tr for b in blocks for rb in b["rule_blocks"] for tr in rb["trials"]]
    print(f"template order: {[TEMPLATE_NAMES[b['template']] for b in blocks]}  "
          f"YES side: {yes_side}  total trials: {len(allt)}")
    for b in blocks:
        n = sum(len(rb["trials"]) for rb in b["rule_blocks"])
        print(f"  {TEMPLATE_NAMES[b['template']]:6s} {n} trials, rule order: "
              f"{[rb['scene'] for rb in b['rule_blocks']]}")
    for b in blocks:
        if full:
            assert len(b["rule_blocks"]) == N_SCENES
        for rb in b["rule_blocks"]:
            if full:
                assert len(rb["trials"]) == 4 * N_ITEMS
                c = Counter(t["condition"] for t in rb["trials"])
                assert all(v == N_ITEMS for v in c.values()) and len(c) == 4
            run, mx = 1, 1
            for x, y in zip(rb["trials"], rb["trials"][1:]):
                run = run + 1 if x["condition"] == y["condition"] else 1
                mx = max(mx, run)
            assert mx <= MAX_SAME_CONDITION_RUN, "condition run too long"
    per = Counter((t["template"], t["rule_id"], t["condition"], t["item"]) for t in allt)
    assert all(v == 1 for v in per.values()) and len(per) == len(allt), "each scenario once per template"
    print("design OK")


def check_audio(stim, base_dir):
    missing = [r["audio_file"] for r in stim if resolve_behavior(base_dir, r["audio_file"]) is None]
    print(f"behavior audio found: {len(stim) - len(missing)}/{len(stim)} (looking in {base_dir})")
    seen = []
    for r in stim:
        if r["scene"] not in seen:
            seen.append(r["scene"])
            files = [os.path.basename(f) for f in find_intros(base_dir, r["scene"])]
            print(f"  intro audio, scene {r['scene']}: {files or 'NONE FOUND'}")
    return missing


# ----------------------------------------------------------------------------------
# Instruction texts (Spanish)
# ----------------------------------------------------------------------------------
def template_instructions(template, part, n_parts, yes_side):
    keys = ("SÍ = tecla E, NO = tecla I" if yes_side == "left"
            else "SÍ = tecla I, NO = tecla E")
    if template == 1:
        body = ("En esta parte decidirás si la acción descrita violó el TEXTO de la regla, es decir, "
                "si la acción está literalmente permitida o prohibida por lo que la regla dice.\n\n"
                "• Fíjate solo en la redacción de la regla.\n"
                "• NO tengas en cuenta si la conducta fue buena o mala, estuvo justificada o debería "
                "ser castigada. Solo nos interesa si la conducta encaja con el significado literal de la regla.")
    elif template == 2:
        body = ("En esta parte decidirás si, en tu opinión personal, la acción fue MORALMENTE INCORRECTA, "
                "es decir, si la persona hizo algo malo o inaceptable, independientemente de lo que diga la regla.\n\n"
                "• Fíjate solo en si la conducta es moralmente incorrecta.\n"
                "• NO tengas en cuenta si la conducta violó la redacción de la regla o si estaba "
                "técnicamente prohibida. Solo nos interesa tu valoración moral de la acción.")
    else:
        body = ("En esta parte decidirás si la persona VIOLÓ LA REGLA o no.")
    return (f"Parte {part} de {n_parts}\n\n{body}\n\n"
            f"Responde con las teclas E (mano izquierda) e I (mano derecha): {keys}.\n"
            f"La posición de SÍ y NO no cambia durante todo el experimento.\n\n"
            f"Pulsa ESPACIO para continuar.")


def rule_intro(rb, yes_side):
    keys = ("SÍ = tecla E · NO = tecla I" if yes_side == "left"
            else "SÍ = tecla I · NO = tecla E")
    return (f"{rb['origin']}\n\n{rb['rule_text']}\n\n"
            f"A continuación verás varias situaciones que pueden violar o no la regla.\n"
            f"La pregunta es: {rb['question']}\n({keys})\n\n"
            f"Pulsa ESPACIO para empezar.")


# Trigger codes (see the module docstring)
C_BLOCK_START = 60      # + template (61-63)
C_BLOCK_END = 91
C_INTRO = 80            # + rule id (81-88)
C_SCENARIO = 150        # + 10*template + cell (161-184)
C_AUDIO_OFFSET = 70     # + template (71-73)
C_RESPONSE = 100        # + template (101-103)
C_QUESTION = 190        # + template (191-193), offset mode: question onset
C_KEY_LEFT, C_KEY_RIGHT = 51, 52
C_END = 255
LAB_PRESETS = {"fa2": dict(trigger="parallel", port="0xD800", pulse=0.01)}


# ----------------------------------------------------------------------------------
# Triggers
# ----------------------------------------------------------------------------------
class Trigger:
    def __init__(self, mode="none", port=None, pulse=0.01):
        self.mode, self.pulse, self.dev = mode, pulse, None
        if mode == "parallel":
            from psychopy import parallel
            self.dev = parallel.ParallelPort(address=int(port, 0) if isinstance(port, str) else port)
            self.dev.setData(0)
        elif mode == "serial":
            import serial
            self.dev = serial.Serial(port, 115200, timeout=0)

    def send(self, code):
        if self.mode == "parallel":
            from psychopy import core
            self.dev.setData(code)
            core.wait(self.pulse)
            self.dev.setData(0)
        elif self.mode == "serial":
            self.dev.write(bytes([code]))
        else:
            print(f"[trigger {code}]")


# ----------------------------------------------------------------------------------
# PsychoPy helpers
# ----------------------------------------------------------------------------------
def open_window(windowed, screen=0):
    from psychopy import visual
    size = (1280, 800)
    if not windowed:           # fullscreen: ask for the real screen size (macOS Retina mismatch)
        try:
            from pyglet import canvas
            scr = canvas.get_display().get_screens()[screen]
            size = (scr.width, scr.height)
        except Exception:
            pass
    win = visual.Window(fullscr=not windowed, size=size, color="grey", units="height",
                        allowGUI=windowed, screen=screen, checkTiming=False)
    for _ in range(3):         # a few flips so the window really appears
        win.flip()
    try:                       # macOS: bring the window to the front and give it keyboard focus
        win.winHandle.activate()
    except Exception:
        pass
    print(f"Window: {'windowed' if windowed else 'fullscreen'} {size}. "
          "If keys are not detected: click once on the PsychoPy window.")
    return win


def keytest(args):
    """Show every key PsychoPy sees, on screen and in the terminal. ESC or q quits."""
    from psychopy import visual, core, event
    win = open_window(True)
    clock = core.Clock()
    txt = visual.TextStim(win, text="Press any keys (ESC or q quits).", color="white", height=0.05)
    last = "(nothing yet)"
    quit_now = False
    while not quit_now:
        for name, ts in event.getKeys(timeStamped=clock):
            last = f"{name!r} at {ts:.3f}"
            print("key:", last)
            if name in ("escape", "q"):
                quit_now = True
        txt.text = f"Press any keys (ESC or q quits).\n\nLast key: {last}"
        txt.draw()
        win.flip()
    win.close()
    core.quit()


def run(args, blocks, stim_dir, yes_side):
    from psychopy import visual, core, event

    use_audio = args.scenario in ("audio", "both")
    use_text = args.scenario in ("text", "both")

    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"sub-{args.participant:02d}_{time.strftime('%Y%m%d_%H%M%S')}_trials.csv")

    sounds, intro_sounds = {}, {}
    if use_audio:
        make_sound = None
        if args.audio_backend in ("ptb", "pygame"):
            try:
                patch_entry_points()
                from psychopy import prefs
                prefs.hardware["audioLib"] = [args.audio_backend]
                if args.audio_backend == "ptb":
                    prefs.hardware["audioLatencyMode"] = 3     # low-latency mode
                if args.audio_device:
                    prefs.hardware["audioDevice"] = [args.audio_device]
                from psychopy import sound
                first = blocks[0]["rule_blocks"][0]["trials"][0]["audio_file"]
                sound.Sound(resolve_behavior(stim_dir, first))   # fails here if the backend is broken
                make_sound = sound.Sound
                print(f"Audio: PsychoPy {args.audio_backend} backend")
            except Exception as e:
                print(f"WARNING: {args.audio_backend} backend failed ({e}); falling back to sounddevice")
        if make_sound is None:
            make_sound = SdSound
            print("Audio: sounddevice backend")
        for blk in blocks:
            for rb in blk["rule_blocks"]:
                if rb["scene"] not in intro_sounds:
                    intro_sounds[rb["scene"]] = [make_sound(p) for p in find_intros(stim_dir, rb["scene"])]
                for tr in rb["trials"]:
                    if tr["audio_file"] not in sounds:
                        sounds[tr["audio_file"]] = make_sound(resolve_behavior(stim_dir, tr["audio_file"]))

    win = open_window(args.windowed, args.screen)
    fps = win.getActualFrameRate() or 60.0
    clock = core.Clock()
    resp_clock = core.Clock()   # reset on the flip that shows the response screen
    trig = Trigger(args.trigger, args.port, args.pulse)

    txt = visual.TextStim(win, text="", color="white", height=0.04, wrapWidth=1.4)
    fix = visual.TextStim(win, text="+", color="white", height=0.07)
    prompt = visual.TextStim(win, text="", color="white", height=0.04, wrapWidth=1.4, pos=(0, 0.25))
    yes_pos, no_pos = ((-0.4, -0.05), (0.4, -0.05)) if yes_side == "left" else ((0.4, -0.05), (-0.4, -0.05))
    lab_yes = visual.TextStim(win, text=LABEL_YES, color=LABEL_COLOR, height=LABEL_HEIGHT, pos=yes_pos)
    lab_no = visual.TextStim(win, text=LABEL_NO, color=LABEL_COLOR, height=LABEL_HEIGHT, pos=no_pos)
    yes_key = KEY_LEFT if yes_side == "left" else KEY_RIGHT   # the key that means YES

    def frames(sec):
        return max(1, int(round(sec * fps)))

    def check_quit():
        if event.getKeys(["escape"]):
            raise KeyboardInterrupt

    def show(stims, sec, code=None, stamp_into=None, name=None, on_flip=None):
        for s in stims:
            s.draw()
        if on_flip is not None:
            win.callOnFlip(on_flip)
        if code is not None:
            win.callOnFlip(trig.send, code)
        if stamp_into is not None:
            win.callOnFlip(lambda: stamp_into.__setitem__(name, clock.getTime()))
        win.flip()
        for _ in range(frames(sec) - 1):
            for s in stims:
                s.draw()
            win.flip()
            check_quit()

    def message(text, code=None, stamp_into=None, name=None, audio=None):
        """Show text until SPACE. If `audio` (list of sounds) is given it is played in sequence
        and SPACE is ignored until it has finished."""
        txt.text = text
        txt.draw()
        if code is not None:
            win.callOnFlip(trig.send, code)
        if stamp_into is not None:
            win.callOnFlip(lambda: stamp_into.__setitem__(name, clock.getTime()))
        event.clearEvents()
        win.flip()
        queue, next_start, played = list(audio or []), None, []
        while True:
            txt.draw()
            win.flip()          # keep flipping so the window keeps receiving events
            now = core.getTime()
            if queue and (next_start is None or now >= next_start):
                snd = queue.pop(0)
                snd.play()
                played.append(snd)
                next_start = now + snd.getDuration() + 0.3
            audio_done = not queue and (next_start is None or now >= next_start)
            names = event.getKeys(["space", "escape"])
            if "escape" in names:
                for s in played:
                    s.stop()
                raise KeyboardInterrupt
            if "space" in names and audio_done:
                for s in played:
                    s.stop()
                return

    def jit(rng_range):
        return random.uniform(*rng_range)

    fields = ["participant", "yes_side", "block", "template", "template_name", "rule_pos", "trial_in_rule",
              "trial", "scene", "rule_id", "condition", "congruency", "letter_viol", "purpose_viol", "item",
              "key", "answer", "rt", "rt_from_audio_onset", "rt_from_audio_offset", "code_scenario", "t_intro", "t_question", "t_scenario", "audio_dur", "t_audio_offset", "t_response_screen",
              "yes_prop_tfm", "audio_file", "question", "origin", "rule_text", "scenario"]
    fh = open(out_path, "w", newline="", encoding="utf-8")
    wr = csv.DictWriter(fh, fieldnames=fields)
    wr.writeheader()

    try:
        message("Bienvenido/a.\n\nEn cada ensayo conocerás una regla y escucharás una breve situación.\n"
                "Después responderás a una pregunta de sí/no sobre esa situación.\n\n"
                "Por favor, mantente quieto/a y mira a la pantalla.\n\nPulsa ESPACIO para continuar.")
        n_done = 0
        for bi, blk in enumerate(blocks, 1):
            t = blk["template"]
            message(template_instructions(t, bi, len(blocks), yes_side), code=C_BLOCK_START + t)
            for rb in blk["rule_blocks"]:
                ts_intro = {}
                message(rule_intro(rb, yes_side), code=C_INTRO + rb["rule_id"], stamp_into=ts_intro, name="t_intro",
                        audio=intro_sounds.get(rb["scene"]) if use_audio else None)
                for tr in rb["trials"]:
                    n_done += 1
                    ts = {}
                    show([fix], jit(FIX_PRE))
                    # scenario
                    cell = 1 + 2 * tr["letter_viol"] + tr["purpose_viol"]   # 1 off, 2 under, 3 over, 4 core
                    snd = sounds.get(tr["audio_file"]) if use_audio else None
                    dur = (snd.getDuration() + AUDIO_TAIL) if snd is not None else SCENARIO_DUR
                    txt.text = tr["scenario"]
                    prompt.text = rb["question"]
                    base = [txt] if use_text else [fix]
                    a_dur = snd.getDuration() if snd is not None else None
                    scen_code = C_SCENARIO + 10 * t + cell
                    if args.response_timing == "offset":
                        # 1) the question alone, 2) a short fixation-only gap, 3) the clip plays with nothing but
                        # the fixation cross on screen, 4) YES/NO appear at the nominal audio offset (no tail/delay)
                        show([prompt, fix], args.question_dur, code=C_QUESTION + t, stamp_into=ts, name="t_question")
                        if args.question_gap > 0:
                            show([fix], args.question_gap)
                        total = a_dur if snd is not None else SCENARIO_DUR
                        show(base, total, code=scen_code, stamp_into=ts, name="t_scenario",
                             on_flip=snd.play if snd is not None else None)
                        if snd is not None:
                            snd.stop()
                        resp_items = (lab_yes, lab_no)
                    else:
                        stims = [prompt] + base
                        if snd is not None:
                            show(stims, a_dur, code=scen_code, stamp_into=ts, name="t_scenario", on_flip=snd.play)
                            # nominal audio offset (onset + clip duration), marked on the first tail frame
                            show(stims, AUDIO_TAIL, code=C_AUDIO_OFFSET + t, stamp_into=ts, name="t_audio_offset")
                            snd.stop()
                        else:
                            show(stims, SCENARIO_DUR, code=scen_code, stamp_into=ts, name="t_scenario")
                        show([fix, prompt], jit(DELAY))
                        resp_items = (prompt, lab_yes, lab_no)
                    # response screen: fixed YES/NO sides
                    for s in resp_items:
                        s.draw()
                    win.callOnFlip(trig.send, C_RESPONSE + t)
                    win.callOnFlip(lambda: ts.__setitem__("t_response_screen", clock.getTime()))
                    win.callOnFlip(resp_clock.reset)
                    event.clearEvents()
                    win.flip()
                    key, rt = None, None
                    t_end = core.getTime() + RESP_TIMEOUT
                    while core.getTime() < t_end and key is None:
                        for s in resp_items:
                            s.draw()
                        win.flip()
                        for kname, ktime in event.getKeys(RESP_KEYS + ["escape"], timeStamped=resp_clock):
                            if kname == "escape":
                                raise KeyboardInterrupt
                            key, rt = kname, ktime
                            break
                    if key is not None:
                        trig.send(C_KEY_LEFT if key == KEY_LEFT else C_KEY_RIGHT)
                        answer = "yes" if key == yes_key else "no"
                    else:
                        answer = ""
                        txt.text = "Demasiado lento"
                        show([txt], SLOW_FEEDBACK)
                    win.flip()
                    # rt = from the response screen. For comparison with self-paced studies we also store the
                    # time from audio onset (and from audio offset): onset-to-response-screen + rt
                    rt_on = rt_off = None
                    if rt is not None and ts.get("t_response_screen") is not None and ts.get("t_scenario") is not None:
                        rt_on = (ts["t_response_screen"] - ts["t_scenario"]) + rt
                        rt_off = rt_on - a_dur if a_dur is not None else None
                    wr.writerow(dict(
                        participant=args.participant, yes_side=yes_side, block=bi, template=t,
                        template_name=TEMPLATE_NAMES[t], rule_pos=tr["rule_pos"],
                        trial_in_rule=tr["trial_in_rule"], trial=n_done, scene=tr["scene"],
                        rule_id=tr["rule_id"], condition=tr["condition"], congruency=tr["congruency"],
                        letter_viol=tr["letter_viol"], purpose_viol=tr["purpose_viol"], item=tr["item"],
                        key=key or "", code_scenario=C_SCENARIO + 10 * t + cell, answer=answer, rt=f"{rt:.4f}" if rt is not None else "",
                        rt_from_audio_onset=f"{rt_on:.4f}" if rt_on is not None else "",
                        rt_from_audio_offset=f"{rt_off:.4f}" if rt_off is not None else "",
                        t_intro=ts_intro.get("t_intro"), t_question=ts.get("t_question"), t_scenario=ts.get("t_scenario"),
                        audio_dur=f"{a_dur:.4f}" if a_dur is not None else "",
                        t_audio_offset=ts.get("t_audio_offset"),
                        t_response_screen=ts.get("t_response_screen"), yes_prop_tfm=tr["yes_prop_tfm"],
                        audio_file=tr["audio_file"], question=rb["question"], origin=tr["origin"],
                        rule_text=tr["rule_text"], scenario=tr["scenario"]))
                    fh.flush()
                    show([fix], jit(ITI))
            trig.send(C_BLOCK_END)
        message("El experimento ha terminado. ¡Gracias!\n\nPulsa ESPACIO para salir.")
    except KeyboardInterrupt:
        print("Aborted by user")
    finally:
        try:
            trig.send(C_END)      # end of run (also after Esc), as in the lab's template
        except Exception:
            pass
        fh.close()
        win.close()
        core.quit()
    print("saved", out_path)


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    ap = argparse.ArgumentParser()
    ap.add_argument("--participant", type=int)
    ap.add_argument("--stim", default=os.path.join(here, "stimuli_es_with_audio.csv"))
    ap.add_argument("--scenario", choices=["audio", "text", "both"], default="audio",
                    help="how the scenario is presented (default: audio)")
    ap.add_argument("--audio-backend", choices=["sounddevice", "ptb", "pygame"], default="ptb",
                    help="sound player: ptb (default, best timing; falls back to sounddevice if it cannot load), "
                         "sounddevice, or pygame.")
    ap.add_argument("--response-timing", choices=["offset", "delayed"], default="offset",
                    help="offset (default): YES/NO appear at audio offset and keys count from then; "
                         "delayed: tail + jittered delay before the response screen")
    ap.add_argument("--question-dur", type=float, default=QUESTION_DUR,
                    help="offset mode: seconds the question is on screen before the audio (default 1.0)")
    ap.add_argument("--question-gap", type=float, default=QUESTION_GAP,
                    help="offset mode: fixation-only gap between the question and the audio onset "
                         "(default 0.5; 0 = the audio starts the moment the question disappears)")
    ap.add_argument("--audio-dir", default="audio", help="folder with behaviors/ and intros/ (e.g. audio_fast)")
    ap.add_argument("--audio-device", default=None, help="output device name for ptb, e.g. \"MacBook Pro Speakers\"")
    ap.add_argument("--templates", default="letter,wrong,rule",
                    help="which template blocks to run (order is still counterbalanced)")
    ap.add_argument("--delay", type=float, nargs=2, metavar=("MIN", "MAX"), default=None,
                    help="jittered gap (s) between scenario end and the response screen (default 0.5 0.8)")
    ap.add_argument("--n-rules", type=int, default=None,
                    help="quick test: only this many rules per template block")
    ap.add_argument("--n-trials", type=int, default=None,
                    help="quick test: only this many trials per rule")
    ap.add_argument("--yes-side", choices=["left", "right"], default=None,
                    help="side of YES for the whole session (default: odd participant = left, even = right)")
    ap.add_argument("--trigger", choices=["none", "parallel", "serial"], default="none")
    ap.add_argument("--port", default=None, help="parallel port address (e.g. 0xD800) or serial device")
    ap.add_argument("--pulse", type=float, default=None, help="trigger pulse length in s (default 0.01)")
    ap.add_argument("--lab", choices=sorted(LAB_PRESETS), default=None,
                    help="lab preset: fa2 = parallel port 0xD800, 10 ms pulse")
    ap.add_argument("--windowed", action="store_true")
    ap.add_argument("--screen", type=int, default=0, help="which monitor for fullscreen (0 = main, 1 = second)")
    ap.add_argument("--dry-run", action="store_true", help="build and check the design, then exit")
    ap.add_argument("--keytest", action="store_true", help="show which keys PsychoPy detects")
    args = ap.parse_args(argv)
    global AUDIO_DIR
    AUDIO_DIR = args.audio_dir
    if args.lab:                       # preset fills what was not given explicitly
        preset = LAB_PRESETS[args.lab]
        if args.trigger == "none":
            args.trigger = preset["trigger"]
        args.port = args.port or preset["port"]
        args.pulse = args.pulse if args.pulse is not None else preset["pulse"]
    if args.pulse is None:
        args.pulse = 0.01

    if args.keytest:
        keytest(args)
        return
    if args.participant is None:
        ap.error("--participant is required")
    if args.delay:
        global DELAY
        DELAY = (min(args.delay), max(args.delay))

    stim = load_stimuli(args.stim)
    stim_dir = os.path.dirname(os.path.abspath(args.stim))
    yes_side = args.yes_side or default_yes_side(args.participant)
    blocks = build_design(stim, args.participant, templates=parse_templates(args.templates),
                          n_rules=args.n_rules, n_trials=args.n_trials)
    check_design(blocks, yes_side, full=not (args.n_rules or args.n_trials))
    missing = check_audio(stim, stim_dir) if args.scenario in ("audio", "both") else []
    if args.dry_run:
        return
    if missing:
        raise SystemExit(f"Missing audio files, e.g. {missing[:3]}. Put the audio/ folder next to the CSV "
                         f"or use --scenario text.")
    run(args, blocks, stim_dir, yes_side)


if __name__ == "__main__":
    main()
