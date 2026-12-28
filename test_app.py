import unittest
import tempfile

from app import Application, catalog_parse, detect


class DetectionTests(unittest.TestCase):
    def test_explicit_request_without_catalog(self):
        result = detect('tocá Gravity de John Mayer porfa', [])
        self.assertEqual(result['title'], 'Gravity')
        self.assertEqual(result['artist'], 'John Mayer')
        self.assertFalse(result['review'])

    def test_artist_only(self):
        result = detect('uno de la banda Airbag', [])
        self.assertEqual(result['title'], '')
        self.assertEqual(result['artist'], 'Airbag')

    def test_optional_alias(self):
        catalog = catalog_parse('Belief | John Mayer | belif')
        self.assertEqual(detect('tocá belif', catalog)['title'], 'Belief')

    def test_chat_is_ignored(self):
        for comment in ['hola desde Argentina', 'por fa', 'gracias', 'qué bien tocás']:
            with self.subTest(comment=comment):
                self.assertIsNone(detect(comment, []))

    def test_ambiguous_artist_needs_review(self):
        self.assertTrue(detect('Gary Moore', [])['review'])


class SessionTests(unittest.TestCase):
    def test_requests_are_grouped_by_viewer(self):
        with tempfile.TemporaryDirectory() as directory:
            app = Application(directory)
            try:
                app.store.ingest('tocá Gravity de John Mayer', 'viewer-1', [], username='viewer-1')
                app.store.ingest('tocá Gravity de John Mayer', 'viewer-2', [], username='viewer-2')
                requests = app.store.state()['requests']
                self.assertEqual(len(requests), 1)
                self.assertEqual(requests[0]['count'], 2)
            finally:
                app.ai.close()
                app.store.db.close()


if __name__ == '__main__':
    unittest.main()
