import datetime as dt

import pytest

from ua509t.emulator import ClockEmulator
from ua509t.protocol import (
    ACK, CHECKSUM_ALGOS, EOT, ETX, QUERY_DATA, QUERY_TEST, STX, SYN, ChecksumChecker, Junk,
    Kind, Mode, StreamDecoder, SyncState, build_ewsd, build_ewsd_status, build_ewsd_test,
    build_s12, build_s12_status, decode_ewsd_status, decode_s12_status, parse_ewsd, parse_s12,
)

T = dt.datetime(2002, 4, 25, 13, 7, 42)   # Thursday


def test_s12_roundtrip():
    st = build_s12_status(summer=True, announcement=False, sync=SyncState.RADIO_HIGH)
    frame = build_s12(T, st)
    assert len(frame) == 18 and frame[0] == STX and frame[-1] == ETX
    assert frame[2:] == b"4130742250402\n\r\x03"
    t = parse_s12(frame)
    assert t.ok and t.clock_time == T and t.weekday == 4
    assert t.status.summer is True and t.status.sync is SyncState.RADIO_HIGH


def test_ewsd_roundtrip_and_layout():
    st = build_ewsd_status(SyncState.RADIO_HIGH, summer=True)
    frame = build_ewsd(T, st)
    assert len(frame) == 22 and frame[0] == SYN and frame[-1] == EOT
    assert frame[1:19] == b"DCE0420713250402" + b"40"
    t = parse_ewsd(frame)
    assert t.ok and t.clock_time == T and not t.is_answer
    assert t.status.raw == 0xE0 and t.status.zone == "MESZ"


def test_ewsd_answer_start_char():
    frame = build_ewsd(T, 0xC0, answer=True)
    assert frame[0] == ACK
    assert parse_ewsd(frame).is_answer


def test_ewsd_status_bits():
    s = decode_ewsd_status(0b01011001)
    assert s.sync is SyncState.QUARTZ and s.summer is False
    assert s.leap_announcement and s.dst_announcement and s.dst_switch
    assert decode_ewsd_status(0x00).sync is SyncState.INVALID
    assert decode_ewsd_status(0x80).sync is SyncState.RADIO_NORMAL


def test_s12_status_bits():
    assert decode_s12_status(0b01000000).summer is False
    assert decode_s12_status(0b10000000).dst_announcement
    assert decode_s12_status(0b00100000).sync is SyncState.INVALID
    assert decode_s12_status(0b00010000).sync is SyncState.RADIO_NORMAL


@pytest.mark.parametrize("algo", list(CHECKSUM_ALGOS))
def test_checksum_autodetect(algo):
    frame = build_ewsd(T, 0xC0, checksum=algo)
    checker = ChecksumChecker("auto")
    ok, name = checker.check(frame)
    assert ok is True
    # a different algorithm might coincide on one frame; the result must still verify
    assert CHECKSUM_ALGOS[name].compute(frame) == CHECKSUM_ALGOS[algo].compute(frame)


def test_checksum_error_detected():
    frame = bytearray(build_ewsd(T, 0xC0))
    frame[6] ^= 0x01
    t = parse_ewsd(bytes(frame), ChecksumChecker("xor"))
    assert t.checksum_ok is False and not t.ok


def test_weekday_mismatch_and_leap_second():
    frame = bytearray(build_s12(T, 0x40))
    frame[2] = ord("1")
    assert "passt nicht" in " ".join(parse_s12(bytes(frame)).errors)
    t = parse_s12(build_s12(dt.datetime(2016, 12, 31, 23, 59, 59), 0x40, leap_second=True))
    assert t.ok and t.leap_second and t.clock_time == dt.datetime(2017, 1, 1)


def test_s12_status_colliding_with_control_chars():
    # Summer time + high accuracy + low bits gives a status byte of 0x02/0x03 (STX/ETX).
    stream = build_s12(T, STX) + build_s12(T, ETX)
    out = StreamDecoder(Mode.S12).feed(stream, 0.0)
    assert [o.status.raw for o in out] == [STX, ETX]


def test_resync_after_garbage_and_split_feed():
    frame = build_ewsd(T, 0xC0)
    dec = StreamDecoder(Mode.EWSD)
    out = dec.feed(b"\xff\x16xx" + frame[:10], 0.0) + dec.feed(frame[10:], 0.05)
    assert isinstance(out[0], Junk)
    assert out[-1].ok and out[-1].clock_time == T


def test_partial_frame_timeout():
    dec = StreamDecoder(Mode.EWSD)
    assert dec.feed(build_ewsd(T, 0xC0)[:8], 0.0) == []
    out = dec.feed(build_ewsd(T, 0xC0), 1.0)
    assert isinstance(out[0], Junk) and out[1].ok


def test_ewsd_test_reply_vs_answer():
    dec = StreamDecoder(Mode.EWSD)
    out = dec.feed(build_ewsd_test(b"123456") + build_ewsd(T, 0xC0, answer=True), 0.0)
    assert out[0].kind is Kind.TEST and out[0].test_data == b"123456"
    assert out[1].kind is Kind.TIME and out[1].is_answer


def test_emulator_answers_queries():
    em = ClockEmulator(Mode.EWSD, periodic=False)
    em.receive(QUERY_DATA)
    em.receive(QUERY_TEST)
    out = StreamDecoder(Mode.EWSD).feed(em.poll(), 0.0)
    assert out[0].kind is Kind.TIME and out[0].is_answer and out[0].ok
    assert out[1].kind is Kind.TEST


@pytest.mark.parametrize("mode", list(Mode))
def test_emulator_corruption_is_detected(mode):
    em = ClockEmulator(mode, checksum="xor")
    em.corrupt_next = True
    t = em.telegram(dt.datetime(2026, 10, 12, 14, 30, 5))
    dec = StreamDecoder(mode, checksum="xor")
    (out,) = dec.feed(t, 0.0)
    assert not out.ok


def test_emulator_periodic_s12():
    em = ClockEmulator(Mode.S12)
    assert em.poll(1_000_000_000.2) == b""          # waits for the next second mark
    out = StreamDecoder(Mode.S12).feed(em.poll(1_000_000_001.0), 0.0)
    assert len(out) == 1 and out[0].ok
    assert em.poll(1_000_000_001.7) == b""
