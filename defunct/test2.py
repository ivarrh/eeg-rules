from psychopy import sound, core, event
from psychopy.hardware import keyboard

# =====================
# Experiment parameters
# =====================
SAMPLE_RATE = 44100
TRIALS = 20
ISI = 1.0  # seconds
TRIGGER_CODE = 10

# =====================
# Keyboard
# =====================
kb = keyboard.Keyboard()

# =====================
# Load sound (preload!)
# =====================
tone = sound.Sound(
    'stimuli/tone.wav',
    backend='ptb',
    sampleRate=SAMPLE_RATE,
    secs=-1  # use full file
)
tone.setVolume(1.0)

# =====================
# (Optional) LSL trigger
# =====================
USE_LSL = False
if USE_LSL:
    from pylsl import StreamInfo, StreamOutlet
    info = StreamInfo('Markers', 'Markers', 1, 0, 'int32')
    outlet = StreamOutlet(info)

def send_trigger(code):
    if USE_LSL:
        outlet.push_sample([code])

# =====================
# Start experiment
# =====================
print("Press space to start")
event.waitKeys(keyList=['space'])

core.wait(1.0)

for trial in range(TRIALS):

    # Play sound
    tone.play()
    send_trigger(TRIGGER_CODE)

    # Wait for sound to finish
    core.wait(tone.getDuration())

    # Inter-stimulus interval
    core.wait(ISI)

    # Escape key
    if 'escape' in kb.getKeys():
        break

print("Done!")
core.quit()
