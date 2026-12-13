"""Tests for the language-aware cleanup pipeline: spoken punctuation (quotes!),
Spanish support, ASR hallucination filtering, and auto language detection.

Pure text-level tests — no models, no audio, no AppKit.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import flow  # noqa: E402  imported after adding the repository root


def en(text: str) -> str:
    return flow.basic_cleanup(text, language="en")


def es(text: str) -> str:
    return flow.basic_cleanup(text, language="es")


class QuoteCommandTests(unittest.TestCase):
    def test_bare_quote_pairs_with_explicit_closer(self):
        self.assertEqual(en("she said quote I'll be there end quote"),
                         'She said "I\'ll be there"')

    def test_engine_commas_around_commands_are_absorbed(self):
        self.assertEqual(en("She said, quote, I'll be there, end quote."),
                         'She said, "I\'ll be there".')

    def test_unquote_closer(self):
        self.assertEqual(en("the sign says quote no entry unquote"),
                         'The sign says "no entry"')

    def test_explicit_open_close(self):
        self.assertEqual(en("open quote hello close quote"), '"Hello"')

    def test_unclosed_explicit_opener_quotes_rest_of_utterance(self):
        self.assertEqual(en("tell her open quote I'll be late"),
                         'Tell her "I\'ll be late"')

    def test_bare_quote_without_closer_is_left_alone(self):
        self.assertEqual(en("can you get a quote from the plumber"),
                         "Can you get a quote from the plumber")

    def test_quote_unquote_wraps_next_word(self):
        self.assertEqual(en("the quote unquote expert"), 'The "expert"')

    def test_quotation_mark_pair(self):
        self.assertEqual(en("quotation mark done quotation mark"), '"Done"')

    def test_spanish_abrir_cerrar_comillas(self):
        self.assertEqual(es("abrir comillas hola cerrar comillas"), '"Hola"')

    def test_spanish_apple_latam_forms(self):
        self.assertEqual(
            es("comillas de apertura buenos días comillas de cierre"),
            '"Buenos días"')

    def test_spanish_comillas_dobles(self):
        self.assertEqual(es("abrir comillas dobles ya voy cerrar comillas dobles"),
                         '"Ya voy"')

    def test_spanish_entre_comillas_paired(self):
        self.assertEqual(es("es entre comillas urgente cerrar comillas"),
                         'Es "urgente"')

    def test_spanish_mentioning_comillas_is_untouched(self):
        self.assertEqual(es("no sé dónde van las comillas en esta frase"),
                         "No sé dónde van las comillas en esta frase")

    def test_double_period_around_closing_quote_spanish_rae_style(self):
        # The engine often ends BOTH the quoted span and the sentence with "."
        # — Spanish keeps the mark outside the quote (RAE).
        self.assertEqual(
            es("Dile abre comillas, ya voy en camino. Cierra comillas. Gracias."),
            'Dile "ya voy en camino". Gracias.')

    def test_double_period_around_closing_quote_english_style(self):
        # English keeps the period inside the closing quote.
        self.assertEqual(en("she said quote on my way. end quote. thanks"),
                         'She said "on my way." thanks')


class SpokenPunctuationEnglishTests(unittest.TestCase):
    def test_new_paragraph_capitalizes(self):
        self.assertEqual(en("first point new paragraph second point"),
                         "First point\n\nSecond point")

    def test_new_line(self):
        # "new line" breaks the line but (like Apple) does not force a capital
        self.assertEqual(en("first line new line second line"),
                         "First line\nsecond line")

    def test_question_mark(self):
        self.assertEqual(en("are you coming question mark"), "Are you coming?")

    def test_question_mark_absorbs_duplicate(self):
        self.assertEqual(en("are you coming question mark?"), "Are you coming?")

    def test_exclamation_point(self):
        self.assertEqual(en("stop right there exclamation point"),
                         "Stop right there!")

    def test_period_at_end(self):
        self.assertEqual(en("send it now period"), "Send it now.")

    def test_period_mid_sentence_capitalizes_next(self):
        self.assertEqual(en("it works period and that's final"),
                         "It works. And that's final")

    def test_period_word_collapse_with_engine_period(self):
        self.assertEqual(en("it works period. next steps"),
                         "It works. Next steps")

    def test_trial_period_is_prose(self):
        self.assertEqual(en("the trial period ends tomorrow"),
                         "The trial period ends tomorrow")

    def test_period_of_time_is_prose(self):
        self.assertEqual(en("a long period of silence followed"),
                         "A long period of silence followed")

    def test_comma_list(self):
        self.assertEqual(en("apples comma bananas comma pears"),
                         "Apples, bananas, pears")

    def test_oxford_comma_is_prose(self):
        self.assertEqual(en("use the oxford comma in this style guide"),
                         "Use the oxford comma in this style guide")

    def test_colon_medical_is_prose(self):
        self.assertEqual(en("colon cancer screening is important"),
                         "Colon cancer screening is important")

    def test_colon_command(self):
        self.assertEqual(en("here's the plan colon ship it"),
                         "Here's the plan: ship it")

    def test_hyphen_joins(self):
        self.assertEqual(en("twenty hyphen five"), "Twenty-five")

    def test_dot_com(self):
        self.assertEqual(en("go to frut dot com now"), "Go to frut.com now")

    def test_underscore_joins(self):
        self.assertEqual(en("john underscore smith"), "John_smith")

    def test_semicolon(self):
        self.assertEqual(en("do it semicolon then rest"), "Do it; then rest")


class SpokenPunctuationSpanishTests(unittest.TestCase):
    def test_punto_at_end(self):
        self.assertEqual(es("dile que sí punto"), "Dile que sí.")

    def test_punto_de_vista_is_prose(self):
        self.assertEqual(es("es un punto de vista interesante"),
                         "Es un punto de vista interesante")

    def test_hasta_cierto_punto_is_prose(self):
        self.assertEqual(es("estoy de acuerdo hasta cierto punto"),
                         "Estoy de acuerdo hasta cierto punto")

    def test_coma(self):
        self.assertEqual(es("pan coma leche coma huevos"),
                         "Pan, leche, huevos")

    def test_en_coma_is_prose(self):
        self.assertEqual(es("el paciente está en coma inducido"),
                         "El paciente está en coma inducido")

    def test_signo_de_interrogacion(self):
        self.assertEqual(es("vienes mañana signo de interrogación"),
                         "Vienes mañana?")

    def test_abrir_interrogacion(self):
        self.assertEqual(es("abrir interrogación vienes signo de interrogación"),
                         "¿Vienes?")

    def test_signo_de_admiracion(self):
        self.assertEqual(es("qué bueno signo de admiración"), "Qué bueno!")

    def test_punto_y_aparte(self):
        self.assertEqual(es("gracias punto y aparte nos vemos"),
                         "Gracias.\n\nNos vemos")

    def test_punto_y_aparte_after_engine_period(self):
        self.assertEqual(es("gracias. punto y aparte nos vemos"),
                         "Gracias.\n\nNos vemos")

    def test_nueva_linea(self):
        # "nueva línea" breaks the line but (like Apple) does not force a capital
        self.assertEqual(es("primero nueva línea segundo"), "Primero\nsegundo")

    def test_punto_y_coma(self):
        self.assertEqual(es("hazlo punto y coma luego descansa"),
                         "Hazlo; luego descansa")

    def test_dos_puntos_command(self):
        self.assertEqual(es("necesito lo siguiente dos puntos pan y leche"),
                         "Necesito lo siguiente: pan y leche")

    def test_dos_puntos_score_is_prose(self):
        self.assertEqual(es("ganamos por dos puntos"), "Ganamos por dos puntos")

    def test_arroba_and_punto_com(self):
        self.assertEqual(es("escribe a maría arroba gmail punto com"),
                         "Escribe a maría@gmail.com")

    def test_guion_bajo(self):
        self.assertEqual(es("usuario guion bajo nuevo"), "Usuario_nuevo")

    def test_capitalizes_after_inverted_question_mark(self):
        self.assertEqual(es("¿hola?"), "¿Hola?")

    def test_no_space_inside_inverted_marks(self):
        self.assertEqual(es("¿ cómo estás ?"), "¿Cómo estás?")


class FillerTests(unittest.TestCase):
    def test_english_fillers_stripped(self):
        self.assertEqual(en("um hello there"), "Hello there")

    def test_spanish_ehm_stripped(self):
        self.assertEqual(es("ehm quiero dos"), "Quiero dos")

    def test_spanish_eh_is_kept(self):
        # "eh" is a real Spanish interjection — must never be stripped.
        self.assertEqual(es("eh tú ven aquí"), "Eh tú ven aquí")

    def test_spanish_este_is_kept(self):
        self.assertEqual(es("este libro es bueno"), "Este libro es bueno")


class StrayLetterTests(unittest.TestCase):
    """A cut-off word start ("c" in "I wanna c work") goes; a letter you meant stays."""

    def test_real_dictation(self):
        self.assertEqual(
            en("Okay, I wanna c work on the page's SEO and get it high on Google "
               "searches. So s deploy agents to accomplish that task."),
            "Okay, I wanna work on the page's SEO and get it high on Google "
            "searches. So deploy agents to accomplish that task.")

    def test_dictations_that_slipped_through(self):
        # Three from one afternoon after the first version shipped.
        for said, want in (
            ("Like the one s slash two second mark, it focuses in.",
             "Like the one slash two second mark, it focuses in."),
            ("It's a r at like the six-second mark.",
             "It's a at like the six-second mark."),     # your "a" stays
            ("so we need to n dial the voice in.",
             "So we need to dial the voice in."),
        ):
            with self.subTest(said=said):
                self.assertEqual(en(said), want)

    def test_letters_meant_are_kept(self):
        for said in (
            "convert it to a p d f file",        # spelled out
            "go from a to z quickly",            # a range
            "pick a or b first",
            "it runs from b through f today",
            "got a b on the test",               # "a" + a letter said "a b"
            "make it two x faster",              # a unit after a number word
            "shoot it in three d now",
            "pick x and y values",               # a pair
            "we need plan b now",                # named by the word before
            "take vitamin c daily",
            "it starts with an s here",
            "run the five k race",
            "label the x axis there",            # compound with the word after
            "send an e mail today",
            "write it in c code",
            "we need Plan C now",                # capitalized
            "the answer is x",                   # at the end
            "a and i are words",                 # a / i are words
            "go to row 5 c 3",                   # next to numbers
        ):
            with self.subTest(said=said):
                self.assertEqual(en(said), said[0].upper() + said[1:])

    def test_spanish_single_letter_words_are_kept(self):
        self.assertEqual(es("pan y leche"), "Pan y leche")


class HallucinationTests(unittest.TestCase):
    def _clean(self, text, mode="basic", language="en"):
        cfg = dict(flow.DEFAULT_CONFIG)
        cfg["cleanup"] = mode
        cfg["language"] = language
        cfg["fuzzy_correct"] = False
        return flow.clean(text, cfg)

    def test_amara_spanish_dropped(self):
        self.assertEqual(
            self._clean("Subtítulos realizados por la comunidad de Amara.org",
                        language="es"), "")

    def test_thanks_for_watching_dropped(self):
        self.assertEqual(self._clean("Thanks for watching!"), "")

    def test_dropped_even_in_none_mode(self):
        self.assertEqual(self._clean("Thanks for watching!", mode="none"), "")

    def test_music_tag_dropped(self):
        self.assertEqual(self._clean("[Música]", language="es"), "")

    def test_plain_thank_you_survives(self):
        self.assertEqual(self._clean("Thank you."), "Thank you.")

    def test_plain_gracias_survives(self):
        self.assertEqual(self._clean("Gracias.", language="es"), "Gracias.")

    def test_repetition_loop_collapses(self):
        self.assertEqual(self._clean("you you you you you you"), "You")

    def test_deliberate_no_no_no_with_commas_survives(self):
        self.assertEqual(self._clean("No, no, no, that's wrong."),
                         "No, no, no, that's wrong.")


class LanguageDetectionTests(unittest.TestCase):
    def test_spanish_detected(self):
        self.assertEqual(
            flow._detect_cleanup_language("¿Dónde está el baño?"), "es")

    def test_english_detected(self):
        self.assertEqual(
            flow._detect_cleanup_language("Let's meet at the café tomorrow"),
            "en")

    def test_auto_mode_applies_spanish_rules(self):
        cfg = dict(flow.DEFAULT_CONFIG)
        cfg["cleanup"] = "basic"
        cfg["language"] = "auto"
        cfg["fuzzy_correct"] = False
        self.assertEqual(flow.clean("hola señora coma qué tal", cfg),
                         "Hola señora, qué tal")

    def test_auto_mode_applies_english_rules(self):
        cfg = dict(flow.DEFAULT_CONFIG)
        cfg["cleanup"] = "basic"
        cfg["language"] = "auto"
        cfg["fuzzy_correct"] = False
        self.assertEqual(flow.clean("send it now period", cfg), "Send it now.")


class ModelResolutionTests(unittest.TestCase):
    def test_parakeet_v2_upgraded_for_spanish(self):
        cfg = {"language": "es",
               "parakeet_model": "mlx-community/parakeet-tdt-0.6b-v2"}
        self.assertEqual(flow._resolve_parakeet_model(cfg),
                         "mlx-community/parakeet-tdt-0.6b-v3")

    def test_parakeet_v2_kept_for_english(self):
        cfg = {"language": "en",
               "parakeet_model": "mlx-community/parakeet-tdt-0.6b-v2"}
        self.assertEqual(flow._resolve_parakeet_model(cfg),
                         "mlx-community/parakeet-tdt-0.6b-v2")

    def test_parakeet_v3_kept_as_is(self):
        cfg = {"language": "es",
               "parakeet_model": "mlx-community/parakeet-tdt-0.6b-v3"}
        self.assertEqual(flow._resolve_parakeet_model(cfg),
                         "mlx-community/parakeet-tdt-0.6b-v3")

    def test_whisper_distil_swapped_for_spanish(self):
        cfg = {"language": "es", "model": "distil-large-v3"}
        self.assertEqual(flow._resolve_whisper_model(cfg), "large-v3-turbo")

    def test_whisper_distil_swapped_for_auto(self):
        cfg = {"language": "auto", "model": "distil-large-v3"}
        self.assertEqual(flow._resolve_whisper_model(cfg), "large-v3-turbo")

    def test_whisper_distil_kept_for_english(self):
        cfg = {"language": "en", "model": "distil-large-v3"}
        self.assertEqual(flow._resolve_whisper_model(cfg), "distil-large-v3")

    def test_whisper_multilingual_kept_for_spanish(self):
        cfg = {"language": "es", "model": "large-v3"}
        self.assertEqual(flow._resolve_whisper_model(cfg), "large-v3")


class SpanishUndoPhraseTests(unittest.TestCase):
    def test_olvidalo_retracts_previous_dictation(self):
        kept, prev_delete = flow.apply_undo("Olvídalo.", flow.DEFAULT_CONFIG)
        self.assertEqual((kept, prev_delete), ("", 1))

    def test_borra_eso_retracts_previous_dictation(self):
        kept, prev_delete = flow.apply_undo("borra eso", flow.DEFAULT_CONFIG)
        self.assertEqual((kept, prev_delete), ("", 1))


class FuzzyGuardTests(unittest.TestCase):
    """The phonetic corrector snaps misheard NAMES to learned spellings. It must
    never rewrite an ordinary word the user actually said: with the terms
    ["GitHub", "CLI", "iPhone"] it used to turn "call" into "CLI" and "phone"
    into "iPhone" in everyday dictation."""

    WORDS = frozenset("""call cell clip clue phone fruit versal parcel give me
        a my is dead fresh the deploy to now love ok she said short""".split())

    def setUp(self):
        if not flow.FUZZY_AVAILABLE:
            self.skipTest("rapidfuzz/jellyfish not installed")
        patcher = mock.patch.object(flow, "_english_words",
                                    return_value=self.WORDS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def fix(self, text, terms):
        return flow.fuzzy_correct_text(text, terms, 0.74)

    def test_three_letter_acronym_is_never_a_fuzzy_target(self):
        self.assertEqual(self.fix("give me a call", ["CLI"]), "give me a call")
        self.assertEqual(self.fix("the Clip is short", ["CLI"]),
                         "the Clip is short")

    def test_lowercase_dictionary_word_is_left_alone(self):
        self.assertEqual(self.fix("my phone is dead", ["iPhone"]),
                         "my phone is dead")
        self.assertEqual(self.fix("fresh fruit", ["früt"]), "fresh fruit")

    def test_capitalized_dictionary_word_opening_a_sentence_is_left_alone(self):
        self.assertEqual(self.fix("Phone me later.", ["iPhone"]),
                         "Phone me later.")
        self.assertEqual(self.fix('"Phone me", she said', ["iPhone"]),
                         '"Phone me", she said')
        self.assertEqual(self.fix("Ok. Phone me", ["iPhone"]), "Ok. Phone me")

    def test_capitalized_dictionary_word_mid_sentence_is_still_repaired(self):
        # "versal" is a (rare) dictionary word, but the engine capitalized it
        # mid-sentence — that is exactly how a misheard name is rendered.
        self.assertEqual(self.fix("deploy to Versal now", ["Vercel"]),
                         "deploy to Vercel now")

    def test_non_dictionary_near_miss_is_repaired(self):
        self.assertEqual(self.fix("I love Frut", ["früt"]), "I love Früt")

    def test_no_dictionary_available_keeps_the_old_behaviour(self):
        with mock.patch.object(flow, "_english_words", return_value=frozenset()):
            self.assertEqual(self.fix("my phone is dead", ["iPhone"]),
                             "my iPhone is dead")


class CorrectionBoundaryTests(unittest.TestCase):
    def test_taught_phrase_with_punctuation_matches_as_a_whole_word(self):
        with mock.patch.object(flow, "load_corrections",
                               return_value={"C++": "C++17", "früt.": "früt"}):
            self.assertEqual(flow.apply_corrections("we use C++ daily"),
                             "we use C++17 daily")
            self.assertEqual(flow.apply_corrections("früt. is great"),
                             "früt is great")

    def test_inner_word_is_not_replaced(self):
        with mock.patch.object(flow, "load_corrections",
                               return_value={"art": "Art"}):
            self.assertEqual(flow.apply_corrections("start the art class"),
                             "start the Art class")


class RegressionTests(unittest.TestCase):
    def test_plain_english_unchanged(self):
        self.assertEqual(en("  hello   world , yes "), "Hello world, yes")

    def test_leading_digit_not_capitalized(self):
        self.assertEqual(en("20 people came"), "20 people came")

    def test_spanish_text_with_english_config_keeps_words(self):
        # Forced-English cleanup on Spanish words must not delete anything
        # (only the "en" filler set applies).
        self.assertEqual(en("hola qué tal todo bien"), "Hola qué tal todo bien")


if __name__ == "__main__":
    unittest.main()
