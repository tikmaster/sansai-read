"""Offline check of the text layer. Run: python test_sansai_read.py"""
from sansai_read import read_text

# Social-mode output of the extension for "SANS AI_": reversed bidi chunks, zero-width noise, Cyrillic look-alikes.
SAMPLE = ("\u2066\u202e\u0405\u200c\u200c\u2063N\u200c\u0410\u034f\u200d\u034f\u0405\u202c\u2069 "
          "\u2066\u202e_\u200c\u0406\u200c\u200c\u0410\u202c\u2069")
assert read_text(SAMPLE) == "SANS AI_", read_text(SAMPLE)
assert read_text("plain text stays plain") == "plain text stays plain"
print("ok")
