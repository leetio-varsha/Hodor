from hodor.voice import device_names, gone


def test_gone_names_the_devices_that_left():
    present = {"MacBook Pro Microphone", "MacBook Pro Speakers"}
    assert gone(present, "AirPods Max", "AirPods Max") == ["AirPods Max"]  # one device, said once
    assert gone(present, "MacBook Pro Microphone", "MacBook Pro Speakers") == []
    assert gone(present, "MacBook Pro Microphone", "AirPods Max") == ["AirPods Max"]
    # a list that could not be read proves nothing: Hodor does not go quiet on it
    assert gone(None, "AirPods Max") == []


def test_a_stand_in_device_list(tmp_path, monkeypatch):
    listing = tmp_path / "devices.txt"
    listing.write_text("MacBook Pro Microphone\n\n  AirPods Max (Лейла)  \n", encoding="utf-8")
    monkeypatch.setenv("HODOR_DEVICE_LIST", str(listing))
    assert device_names() == {"MacBook Pro Microphone", "AirPods Max (Лейла)"}
    monkeypatch.setenv("HODOR_DEVICE_LIST", str(tmp_path / "missing.txt"))
    assert device_names() is None
