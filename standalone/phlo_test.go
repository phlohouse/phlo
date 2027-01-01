package main

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"strings"
	"testing"
)

// What Python's lzma packed.
const (
	packedText  = "00361a4a1f08a026034d07278146e228428d8a74b03b00230a5557cf2e99b9e490d58cb40aa990dcf77a358ff4f212a14b3fdd1c7b0e0d95a4d91289f6cce40f36b5e51fa73d6ac46d81c60340f0b3eecde46fba3a692e3a2920912256230fe793bd47141c3a942aa0058db3b873cdaa31901e3b4ec7b01202cb89b7992e7a5bc2e0bc5b95010586566aaafc1c74b203d78478ba102bff3ff36162ac59e7a4c4a20e665e3b158d4bfd882ea8ba2a3cec24960d9e9c7c62e8c430d1ef02087715c48da5d2516687d355e51f2ebbf5a467c012df8bc402282b1409929f286f6be703780601bed26d2b1de2476fb3c5374d32853ead50e761eec1a8cf7cc943a6facf087ea40ce8bafb1c2f478db050fc7157179cb9f4142776d3f2f68720eeb91cad3bb464b40f5589d9f3ddb672416dd7e20236615d70dead7b735656620f027243ad1a9ecaa8b06e9ca5a984f6dbfb7e6890a1e6327ddf3be4f3f735dbdd3926126e108a81130caf8b0e8313ba78fb622d8a41e108b191534733d712660422999338b9c744d2bfd66550b445a0d75af7ceb95b0c9d85f346318403376eeed18551d4a9bdef383bba14b627199e3c2855b12a740bf7d4885984feab194667c6b69d94392ee10529a6b58f0b667db528d604ec528ca6c6ae1694093d1b32021fa9e96c1091f861505db832d864af7a58a78711fcbe53c7173129c252ff41f11d5abb92089fd5172e8d6d95b7cc8a998b10effeb970e554d34f4cab9110e0e5fdf7aca9e7bc899e58b47970adfce15011223faf3e7d2b23e6b1532462a2a597b1daa617c94d312c7773e66718169d68f06a822a98c2257ce03a90ebbf1956af6eaa7ad18fc804aca878961b8d8fc2ec372aa06b6ee8340367deb5b0c5e7d85e53b94118c7a81fb5ec9cec78de4af01edecad0f25661d010a1f01e21f1e61ea941804372be6c0dd22bee1d36c4e3a9a8042e17595c07aad12dbe52592b37c97383a6c67e72e539efe9174a2ca00ffa50c5ca4944db3635efafa6b465b606d31ca0ac140ebb5c40963ba75af4afc465fd226ddca3fc5b1cb8b2b61c62b908e487f05d49ebee8a46675ed513ee03e9474ccd356e2edd6200a8de2a04aa65609b6a9084eff92a7da98628b46fe9e707c491bcafc8f5ffff3fe0fb00"
	packedCalls = "0074bb4be117ba1e6fe4dac97ac0a06ebc77ee823edb0c718583290ab07f1569ce709d52a145e531046eb12250bbf74f28d2a288c9e6de5c348af0856bbccd9b88c3bbc10fb858d119fdb41da16ad86945a60740b91ca18ba14c07ac47ef84caf9757118190ee1a7e7ce27156a7fa69d603edbe34e0f4c9601c7707c10ef0f302f9eae2c8eda5babdfe57d4d53e8caa606065d355cae4a6e66fbe478785504322f0f0a43f90fccf21416a663cda81d66e070a8da27224b86a0de19af27dcc39803d607105d0f7f6e359171b5b90e4363e73925d6c77ca5a92c359d6aecb59e84d7f1ebef802ad6b5457b2ecf23e844e055375eeff1edbf8095784b262d2e47702f45eb9a3325c1633ab2457f01ccb366660a303c35ef04d180cb1061e2be3f511ab856a08666077b852a67eeb29e1f017f49e26d026d80c9a4cf2e37424c5e5e26bcce649b305149d92ac0b4e8f511c11ff87ad3e77adf5e5beab69c2363e3b697a315a7a84baf0b56110f1c1ae536342e7b4bd96203dad06cb947fc09f3a070598b43e4313471aad05fb2fbeff93f77f947d6136cebe15bfa8deeab679e853a23e91093382f338b2dfe17b4d734113441803619daabfffff0d985ad"
)

func padded(t *testing.T, s string) []byte {
	b, err := hex.DecodeString(s)
	if err != nil {
		t.Fatal(err)
	}
	return append(b, make([]byte, spare)...)
}

func TestUnpacksWhatPythonPacked(t *testing.T) {
	for _, c := range []struct {
		packed string
		size   int
		x86    bool
		sha    string
	}{
		{packedText, 8882, false, "0040ee8c8e4fc9fc04226f5ac544423b70510709a798dff4bf3f9f885a859238"},
		{packedCalls, 883, true, "d82c718961771ac82546f796a069dfb62d6f1a2876aa2bb42d3e971a52d8a599"},
	} {
		out, err := unlzma(padded(t, c.packed), c.size, func(int) {})
		if err != nil {
			t.Fatal(err)
		}
		if c.x86 {
			unfilterX86(out)
		}
		if sum := sha256.Sum256(out); hex.EncodeToString(sum[:]) != c.sha {
			t.Error("other bytes came out")
		}
	}
}

func TestRefusesDamage(t *testing.T) {
	for _, s := range []string{"00ffffffffffffffffffffffff", packedText[:400], ""} {
		if _, err := unlzma(padded(t, s), 8882, func(int) {}); err == nil {
			t.Error("took a damaged stream")
		}
	}
}

func TestReadsTheList(t *testing.T) {
	p, err := readPack("id\ttrial\nprogram\thttps://a/phlo\nchunk\t0\t7\t9\tx86\tab\nfile\t493\t0\t4\tbin/a\nfile\t420\t4\t5\tsite/b c\nlink\ta\tbin/z", 100)
	if err != nil {
		t.Fatal(err)
	}
	c := p.chunks[0]
	if p.id != "trial" || p.program != "https://a/phlo" || c.at != 100 || !c.x86 || c.files[1].path != "site/b c" || p.links[0] != (link{"bin/z", "a"}) {
		t.Errorf("read %+v", p)
	}
}

func TestFindsTheProjectOfAScript(t *testing.T) {
	for script, want := range map[string]string{
		"#!/bin/sh\n'''exec' '/a b/c/.venv/bin/python' \"$0\"": "/a b/c",
		"#!/x/.venv/bin/python3\n":                             "/x",
		"#!/bin/sh\n":                                          "",
	} {
		if got := placeIn(script); got != want {
			t.Errorf("%q: %q", script, got)
		}
	}
}

func TestSaysWhenTheProjectHasAnotherPhlo(t *testing.T) {
	const more = "[[package]]\nname = \"phlo-dbos\"\nversion = \"9\"\n\n[[package]]\nname = \"phlo\"\n"
	for lock, want := range map[string]string{
		"": "",
		more + "version = \"1.0\"\nsource = { registry = \"https://pypi.org/simple\" }\n":             "",
		more + "version = \"0.9\"\nsource = { registry = \"https://pypi.org/simple\" }\n":             "uv.lock has phlo 0.9",
		more + "version = \"1.0\"\nsource = { git = \"https://x/phlo?rev=758e6cb4fc#758e6cb4fc\" }\n": "(1.0, commit 758e6cb), so it gets that one and not the released 1.0",
	} {
		store, root := t.TempDir(), t.TempDir()
		for dir, text := range map[string]string{store: more + "version = \"1.0\"\n", root: lock} {
			if err := os.WriteFile(dir+"/uv.lock", []byte(text), 0o666); err != nil {
				t.Fatal(err)
			}
		}
		if got, err := otherPhlo(store, root); err != nil || !strings.Contains(got, want) || (want == "") != (got == "") {
			t.Errorf("%q: %q, %v", lock, got, err)
		}
	}
}

func TestKnowsWhenToUpgradeAProjectItself(t *testing.T) {
	for args, want := range map[string]bool{
		"upgrade plan --released":            true,
		"--no-color upgrade plan --released": true,
		"upgrade plan":                       false,
		"query --released":                   false,
		"--released":                         false,
	} {
		if got := followsReleases(strings.Fields(args)); got != want {
			t.Errorf("%q: %v", args, got)
		}
	}
}
