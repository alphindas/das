"""Conversation mode: what ends it and what is ignored. No model is asked: plain word lists.

After "Hey Jarvis", DAS keeps listening after each reply (see voice_loop.py). It ends only if
EVERYTHING you said is an end phrase: "thank you" ends it, "thank you, now open YouTube" is a
normal request. Words that add nothing ("okay", "Jarvis", "please") are set aside first.
"""

from backend.tools.pick import plain_words

# Set aside before looking for an end phrase.
SOFT_WORDS = {"hey", "hi", "please", "jarvis", "das", "ok", "okay", "alright", "so", "very", "much",
              "a", "lot", "then", "just", "ഹേ", "ഹേയ്", "ജാർവിസ്", "പ്ലീസ്", "വളരെ"}

_END_ENGLISH = ("thank you", "thanks", "that's all", "that is all", "that's it", "bye", "goodbye",
                "good bye", "leave it", "nothing", "nothing else", "no thanks", "no thank you",
                "stop listening", "go to sleep", "done", "i'm done", "that'll do")
_END_MALAYALAM = ("നന്ദി", "താങ്ക്സ്", "താങ്ക് യൂ", "താങ്ക്യൂ", "മതി", "മതിയായി", "ഇത്ര മതി",
                  "ഇനി ഒന്നും വേണ്ട", "ഒന്നും വേണ്ട", "വേണ്ട", "വിട്ടേക്ക്", "വിട്ടോ", "പോട്ടെ", "ശരി മതി",
                  "ബൈ", "പിന്നെ കാണാം")
# Speech-to-text often writes a Malayalam word in English letters.
_END_IN_ENGLISH_LETTERS = ("nandi", "nandhi", "nanni", "mathi", "mathiyayi", "venda", "onnum venda",
                           "vittekku", "pinne kaanam", "pinne kanam")

END_PHRASES = [plain_words(phrase)
               for phrase in _END_ENGLISH + _END_MALAYALAM + _END_IN_ENGLISH_LETTERS]

# Noises that are not a request.
FILLER_WORDS = {"hmm", "hm", "mm", "mmm", "mhm", "uh", "um", "uhh", "umm", "ah", "oh", "eh", "huh",
                "ok", "okay", "ഉം", "ഹും", "ഹ്മ്", "ആ", "ഓ", "ഓക്കേ"}

LANGUAGES = ("en-IN", "ml-IN")


def is_end(text):
    """True if the whole of what was said is one or more end phrases."""
    words = [word for word in plain_words(text or "") if word not in SOFT_WORDS]
    reached = {0}                       # how many words can be explained by end phrases
    for start in range(len(words)):
        if start in reached:
            reached.update(start + len(phrase) for phrase in END_PHRASES
                           if words[start:start + len(phrase)] == phrase)
    return bool(words) and len(words) in reached


def why_ignore(text, lang):
    """Why a follow-up is not a request, or None if it is one."""
    words = plain_words(text or "")
    if sum(len(word) for word in words) < 2:
        return "nothing understood"
    if all(word in FILLER_WORDS for word in words):
        return "only a filler sound"
    if lang not in LANGUAGES:
        return f"not English or Malayalam ({lang})"
    return None


class Conversation:
    """What one conversation remembers between replies."""

    def __init__(self):
        self.quiet_seconds = 0.0        # waited without a request since the last reply
        self.ignored = 0                # ignored utterances in a row

    def request_answered(self):
        self.quiet_seconds = 0.0
        self.ignored = 0
