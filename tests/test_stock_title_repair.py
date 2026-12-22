"""Gate tests for the publish-time title repair. No network, no credentials."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stock_publish as sp


def seo_with(question, title):
    return {"title": title, "description": "Comment your answer below.\n\n❓ " + question + "\n👉 options"}


class TitleRepair(unittest.TestCase):
    def test_fragment_title_rebuilt_from_manifest_question(self):
        seo = seo_with("राष्ट्रपति का चुनाव कैसे होता है?", "राष्ट्रपति का चुनाव कै का सच! 😱 Indian Polity GK #shorts")
        self.assertEqual(sp.repaired_title(seo["title"], seo, {}), "राष्ट्रपति का चुनाव कैसे होता है? | Indian Polity GK #shorts")

    def test_manifest_question_field_used(self):
        seo = seo_with("ग्रेशम का नियम क्या कहता है?", "ग्रेशम का नियम क्या कहता क्या आप जानते हैं? 🤔 Exam GK Quiz #shorts")
        self.assertEqual(sp.repaired_title(seo["title"], seo, {"question": "ग्रेशम का नियम क्या कहता है?"}),
                         "ग्रेशम का नियम क्या कहता है? | Exam GK Quiz #shorts")

    def test_full_question_title_left_alone(self):
        seo = seo_with("भारत गणतंत्र कब बना?", "भारत गणतंत्र कब बना? ❌ Exam GK Quiz #shorts")
        self.assertEqual(sp.repaired_title(seo["title"], seo, {}), seo["title"])

    def test_title_without_manifest_question_left_alone(self):
        title = "धन विधेयक का सच! Economy GK #shorts"
        self.assertEqual(sp.repaired_title(title, {"title": title}, {}), title)

    def test_repaired_title_stays_within_youtube_limit(self):
        seo = seo_with("1977 में पंचायती राज व्यवस्था की समीक्षा के लिए गठित समिति की मध्यस्थता किसने की थी?",
                       "1977 में पंचायती राज व्यवस्था का सच! Indian Polity GK #shorts")
        out = sp.repaired_title(seo["title"], seo, {})
        self.assertLessEqual(len(out), 100)
        self.assertIn("#shorts", out)


if __name__ == "__main__":
    unittest.main()
