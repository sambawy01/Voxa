import io
import json
import unittest
import zipfile
from xml.etree import ElementTree

from music import build_dawproject_bytes


class ForgeArchive(unittest.TestCase):
    def test_regular_export(self):
        label='Kick & Bass "1"'
        raw=build_dawproject_bytes('mix',120,{label:b'audio'})
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertNotIn('voxa/dpr.json',z.namelist())
            doc=ElementTree.fromstring(z.read('project.xml'))
            self.assertEqual(doc.find('.//Track').get('name'),label)
            self.assertEqual(doc.find('.//Clip').get('name'),label)

    def test_instrumented_export(self):
        raw=build_dawproject_bytes('mix',110,{'A':b'A','B':b'B'},audit={'meter':3})
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            doc=ElementTree.fromstring(z.read('project.xml'))
            self.assertEqual(doc.find('.//TimeSignature').get('numerator'),'3')
            info=json.loads(z.read('voxa/dpr.json'))
            self.assertEqual([z.read(m['path']) for m in info['media']],[b'A',b'B'])

    def test_invalid_transport(self):
        for tempo in (-100,float('nan')):
            with self.assertRaises(ValueError):
                build_dawproject_bytes('test',tempo,{'audio':b'bad'})
