# python - << 'EOF'
from psychopy import sound, core

tone = sound.Sound(
    '/audio_test/phone_core_50.wav',
    backend='ptb',
    secs=0.1
)
tone.play()
core.wait(0.2)
print("Played tone via PsychoPy")
EOF
