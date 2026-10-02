"""Source-time labels from editor XML, including NTSC and file references."""
import pytest

from rally_eval.io import load_intervals


def write_xml(tmp_path, *, ntsc='FALSE', second_in=300, source_id='source', effect=''):
    path = tmp_path / 'rallies.xml'
    path.write_text(f'''<xmeml><sequence><rate><timebase>24</timebase></rate><media>
    <video><track><clipitem><start>0</start><end>60</end><in>30</in><out>90</out>
    <file id="source"><pathurl>file:///match.mp4</pathurl><duration>900</duration>
    <rate><timebase>30</timebase><ntsc>{ntsc}</ntsc></rate></file>{effect}</clipitem>
    <clipitem><start>60</start><end>90</end><in>{second_in}</in><out>330</out>
    <file id="{source_id}"/></clipitem></track></video>
    <audio><track><clipitem><in>30</in><out>90</out><file id="source"/></clipitem>
    </track></audio></media></sequence></xmeml>''')
    return path


def test_xml_uses_source_frames_and_ignores_audio(tmp_path):
    intervals, meta = load_intervals(write_xml(tmp_path))
    assert intervals == [(1, 3), (10, 11)]
    assert meta['source_duration_seconds'] == 30
    assert meta['source_fps'] == 30
    assert len(meta['annotation_sha256']) == 64


def test_xml_uses_ntsc_source_rate(tmp_path):
    intervals, meta = load_intervals(write_xml(tmp_path, ntsc='TRUE'))
    assert intervals[0] == pytest.approx((1.001, 3.003))
    assert meta['source_duration_seconds'] == pytest.approx(30.03)


@pytest.mark.parametrize('kwargs,match', [
    ({'second_in': 50}, 'overlap'),
    ({'second_in': -1}, 'outside'),
    ({'source_id': 'missing'}, 'resolved source'),
    ({'effect': '<filter/>'}, 'retimed'),
])
def test_xml_rejects_ambiguous_labels(tmp_path, kwargs, match):
    with pytest.raises(ValueError, match=match):
        load_intervals(write_xml(tmp_path, **kwargs))
