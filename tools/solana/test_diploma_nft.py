# python -m unittest tools/solana/test_diploma_nft.py
import base64, builtins, contextlib, hashlib, io, json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import diploma_nft as dz
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

class T(unittest.TestCase):
    def test_base58(self):
        self.assertEqual(dz.b58decode(dz.SYSTEM_PROGRAM), b"\0" * 32)
        self.assertEqual(len(dz.b58decode(dz.CORE_PROGRAM)), 32)
        for b in [b"", b"\0\0\x01", bytes(range(64))]: self.assertEqual(dz.b58decode(dz.b58encode(b)), b)
        self.assertEqual(dz.b58encode(b"hello world"), "StV1DL6CwTryKyV")
        self.assertEqual(dz.b58encode(dz.b58decode(dz.CORE_PROGRAM)), dz.CORE_PROGRAM)

    def test_wallet_formats(self):
        kp = dz.Keypair(bytes(range(32)))
        d = Path(__file__).parent / "_tmp_key.txt"
        try:
            d.write_text(dz.b58encode(bytes(range(32)) + kp.public)); self.assertEqual(dz.load_wallet(str(d)).address, kp.address)
            d.write_text(json.dumps(list(bytes(range(32)) + kp.public))); self.assertEqual(dz.load_wallet(str(d)).address, kp.address)
            d.write_text(dz.b58encode(bytes(range(32)) + b"\1" * 32))
            with self.assertRaises(SystemExit): dz.load_wallet(str(d))
        finally: d.unlink()

    def test_borsh(self):
        self.assertEqual(dz.create_collection_data("AB", "u"), b"\x01" + b"\x02\0\0\0AB" + b"\x01\0\0\0u" + b"\0")
        data = dz.create_asset_data("N", "U", [dz.permanent_freeze_plugin(True), dz.attributes_plugin([("k", "v")])])
        self.assertEqual(data, b"\0" + b"\0" + b"\x01\0\0\0N" + b"\x01\0\0\0U" + b"\x01" + b"\x02\0\0\0" +
                         b"\x05\x01\x00" + b"\x06" + b"\x01\0\0\0" + b"\x01\0\0\0k" + b"\x01\0\0\0v" + b"\x00")
        self.assertEqual(dz.shortvec(0), b"\0"); self.assertEqual(dz.shortvec(127), b"\x7f"); self.assertEqual(dz.shortvec(128), b"\x80\x01"); self.assertEqual(dz.shortvec(16384), b"\x80\x80\x01")

    def test_transaction_layout(self):
        payer, coll, asset = dz.Keypair(b"\1" * 32), dz.Keypair(b"\2" * 32), dz.Keypair(b"\3" * 32)
        bh = dz.b58encode(b"\7" * 32)
        ix = dz.asset_ix(payer, coll.address, asset, "Diploma 2026 · 0123abcd", "https://ipfs.io/ipfs/" + "b" * 59 + "/meta/" + "0" * 64 + ".json",
                         dz.chain_attrs({"hash": "ab" * 32, "type": "Temsili", "issuer": "did:web:diploma-zinciri.bllufuk04.workers.dev:api:did"}, 2026))
        msg, signers = dz.compile_message(payer.address, dz.budget_ixs(20000) + [ix], bh)
        tx = dz.sign_tx((msg, signers), [payer, asset])
        self.assertLess(len(tx), 1232)
        self.assertEqual(signers, [payer.address, asset.address])
        # header: 2 signers (both writable), readonly unsigned = Core, System, ComputeBudget
        self.assertEqual(msg[:3], bytes([2, 0, 3]))
        n = msg[3]; keys = [dz.b58encode(msg[4 + 32 * i: 36 + 32 * i]) for i in range(n)]
        self.assertEqual(keys[:3], [payer.address, asset.address, coll.address])      # signers first, then writable collection
        self.assertEqual(set(keys[3:]), {dz.CORE_PROGRAM, dz.SYSTEM_PROGRAM, dz.COMPUTE_BUDGET})
        self.assertEqual(msg[4 + 32 * n: 36 + 32 * n], b"\7" * 32)
        # Signatures verify over the message.
        self.assertEqual(tx[0], 2)
        Ed25519PublicKey.from_public_bytes(payer.public).verify(tx[1:65], msg)
        Ed25519PublicKey.from_public_bytes(asset.public).verify(tx[65:129], msg)
        with self.assertRaises(ValueError): dz.sign_tx((msg, signers), [payer])
        # Instruction account indices map back to the CreateV1 account order.
        at = 36 + 32 * n; ixs = msg[at]; at += 1
        for _ in range(ixs - 1): at += 1; la = msg[at]; at += 1 + la; ld = msg[at]; at += 1 + ld
        self.assertEqual(keys[msg[at]], dz.CORE_PROGRAM); at += 1
        la = msg[at]; idx = list(msg[at + 1: at + 1 + la])
        self.assertEqual([keys[i] for i in idx], [asset.address, coll.address, payer.address, payer.address, dz.CORE_PROGRAM, dz.CORE_PROGRAM, dz.SYSTEM_PROGRAM, dz.CORE_PROGRAM])

    def test_deterministic_address(self):
        c = dz.b58decode(dz.Keypair(b"\2" * 32).address)
        a1, a2 = dz.asset_keypair(c, "ab" * 32), dz.asset_keypair(c, "ab" * 32)
        self.assertEqual(a1.address, a2.address)
        self.assertNotEqual(a1.address, dz.asset_keypair(c, "cd" * 32).address)
        self.assertNotEqual(a1.address, dz.asset_keypair(b"\9" * 32, "ab" * 32).address)

    def test_parse_asset_as_program_writes_it(self):
        owner, coll = dz.Keypair(b"\1" * 32), dz.Keypair(b"\2" * 32)
        attrs = [("VC SHA-256", "ab" * 32), ("Durum", "Geçerli")]
        asset = b"\x01" + owner.public + b"\x02" + coll.public + dz.bstr("Diploma 2026 · abababab") + dz.bstr("https://x/y.json") + b"\0"
        h = len(asset)
        freeze = b"\x05\x01"; att = b"\x06" + dz.u32(len(attrs)) + b"".join(dz.bstr(k) + dz.bstr(v) for k, v in attrs)
        off_f = h + 9; off_a = off_f + len(freeze); reg_off = off_a + len(att)
        registry = b"\x04" + dz.u32(2) + b"\x05\x02" + dz.u64(off_f) + b"\x06\x02" + dz.u64(off_a) + dz.u32(0)
        data = asset + b"\x03" + dz.u64(reg_off) + freeze + att + registry
        self.assertEqual(len(data), dz.asset_size("Diploma 2026 · abababab", "https://x/y.json", attrs))
        p = dz.parse_asset(data)
        self.assertEqual(p["owner"], owner.address); self.assertEqual(p["updateAuthority"], ("Collection", coll.address))
        self.assertEqual(p["plugins"]["Attributes"]["VC SHA-256"], "ab" * 32); self.assertEqual(p["plugins"]["Attributes"]["Durum"], "Geçerli")
        self.assertTrue(p["plugins"]["PermanentFreezeDelegate"]["frozen"])
        with self.assertRaises(ValueError): dz.parse_asset(b"\x05" + data[1:])
        coll_data = b"\x05" + owner.public + dz.bstr("Örnek Üniversite - 2026 Mezunları") + dz.bstr("u") + dz.u32(3) + dz.u32(3)
        self.assertEqual(dz.parse_collection(coll_data)["numMinted"], 3)

    def test_load_diplomas_and_hash_matches_site(self):
        tmp = Path(__file__).parent / "_tmp_dip"; tmp.mkdir(exist_ok=True)
        try:
            enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode()
            jwt = enc({"alg": "ES256"}) + "." + enc({"type": ["VerifiableCredential", "DiplomaCredential"], "issuer": {"id": "did:web:x"}, "credentialSubject": {"representative": True}}) + ".sig"
            (tmp / "a.jwt").write_text(jwt + "\n"); (tmp / "b.jwt").write_text(jwt)
            ds = dz.load_diplomas(tmp)
            self.assertEqual(len(ds), 1); self.assertEqual(ds[0]["hash"], hashlib.sha256(jwt.encode()).hexdigest())
            self.assertEqual(ds[0]["type"], "Temsili"); self.assertEqual(ds[0]["issuer"], "did:web:x")
        finally:
            for f in tmp.iterdir(): f.unlink()
            tmp.rmdir()


def asset_bytes(owner, coll, h, attrs):
    asset = b"\x01" + owner.public + b"\x02" + coll.public + dz.bstr("Diploma 2026 · " + h[:8]) + dz.bstr("https://x/y.json") + b"\0"
    freeze, att = b"\x05\x01", dz.attributes_data(attrs)
    off_f = len(asset) + 9; off_a = off_f + 2; reg = off_a + len(att)
    return asset + b"\x03" + dz.u64(reg) + freeze + att + b"\x04" + dz.u32(2) + b"\x05\x02" + dz.u64(off_f) + b"\x06\x02" + dz.u64(off_a) + dz.u32(0)

class FakeChain:
    """Ağa çıkmadan zinciri taklit eder: imzayı doğrular, yetkiyi denetler, UpdatePluginV1'i hesaba uygular."""
    def __init__(self, uni, coll): self.uni, self.coll, self.acc, self.sent = uni, coll, {}, 0
    def accounts(self, addrs): return {a: self.acc.get(a) for a in addrs}
    def blockhash(self): return dz.b58encode(b"\7" * 32)
    def statuses(self, sigs): return [{"err": None, "confirmationStatus": "confirmed"} for _ in sigs]
    def run(self, tx, commit):
        assert tx[0] == 1; sig, msg = tx[1:65], tx[65:]
        n = msg[3]; keys = [dz.b58encode(msg[4 + 32 * i: 36 + 32 * i]) for i in range(n)]
        Ed25519PublicKey.from_public_bytes(msg[4:36]).verify(sig, msg)
        at = 36 + 32 * n; assert msg[at] == 1; at += 1
        assert keys[msg[at]] == dz.CORE_PROGRAM; la = msg[at + 1]; idx = list(msg[at + 2: at + 2 + la]); at += 2 + la
        ln = msg[at] & 0x7F; at += 1
        if msg[at - 1] & 0x80: ln |= msg[at] << 7; at += 1
        data = msg[at: at + ln]; assert at + ln == len(msg) and data[:2] == b"\x06\x06"
        accounts = [keys[i] for i in idx]
        assert accounts[1] == self.coll.address and accounts[3:] == [dz.CORE_PROGRAM, dz.SYSTEM_PROGRAM, dz.CORE_PROGRAM]
        if accounts[2] != self.uni.address: return {"InstructionError": [0, {"Custom": 26}]}
        r = dz.Reader(data, 2); attrs = [(r.str(), r.str()) for _ in range(r.u32())]
        if commit: self.acc[accounts[0]]["data"] = asset_bytes(self.uni, self.coll, attrs[0][1], attrs); self.sent += 1
    def simulate(self, tx): return {"err": self.run(tx, False), "logs": []}
    def send(self, tx): self.run(tx, True); return dz.b58encode(tx[1:65])

class Iptal(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).parent / "_tmp_iptal"; self.tmp.mkdir(exist_ok=True)
        self.uni, self.coll = dz.Keypair(b"\1" * 32), dz.Keypair(b"\2" * 32)
        self.chain = FakeChain(self.uni, self.coll)
        self.chain.acc[self.coll.address] = {"owner": dz.CORE_PROGRAM, "data": b"\x05" + self.uni.public + dz.bstr("Örnek Üniversite - 2026 Mezunları") + dz.bstr("u") + dz.u32(2) + dz.u32(2)}
        (self.tmp / "uni.txt").write_text(dz.b58encode(b"\1" * 32 + self.uni.public)); (self.tmp / "baska.txt").write_text(dz.b58encode(b"\3" * 32 + dz.Keypair(b"\3" * 32).public))
        enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).rstrip(b"=").decode(); self.adr = {}
        for ad in ("Ada", "Can"):
            jwt = enc({"alg": "ES256"}) + "." + enc({"type": ["VerifiableCredential", "DiplomaCredential"], "issuer": {"id": "did:web:x"}, "credentialSubject": {"name": ad, "diploma": {"program": "Test", "code": "TEST-1"}}}) + ".sig"
            (self.tmp / f"{ad}.jwt").write_text(jwt); h = hashlib.sha256(jwt.encode()).hexdigest()
            self.adr[ad] = dz.asset_keypair(self.coll.public, h).address
            self.chain.acc[self.adr[ad]] = {"owner": dz.CORE_PROGRAM, "data": asset_bytes(self.uni, self.coll, h, dz.chain_attrs({"hash": h, "type": "Diploma", "issuer": "did:web:x"}, 2026))}
        self.old = dz.Rpc, dz.time.sleep; dz.Rpc = lambda url: self.chain; dz.time.sleep = lambda s: None
    def tearDown(self):
        dz.Rpc, dz.time.sleep = self.old
        for f in self.tmp.iterdir(): f.unlink()
        self.tmp.rmdir()
    def cli(self, *args, cevap="evet"):
        out, old = io.StringIO(), (sys.argv, builtins.input)
        sys.argv = ["diploma_nft.py", "iptal", "--koleksiyon", self.coll.address, *args]; builtins.input = lambda q="": cevap
        try:
            with contextlib.redirect_stdout(out): dz.main()
        finally: sys.argv, builtins.input = old
        return out.getvalue()
    def durum(self, ad): return dz.parse_asset(self.chain.acc[self.adr[ad]]["data"])["plugins"]

    def test_iptal_ve_geri_al(self):
        once = self.chain.acc[self.adr["Ada"]]["data"]
        out = self.cli("--klasor", str(self.tmp / "Ada.jwt"), "--anahtar", str(self.tmp / "uni.txt"))
        self.assertIn("Ada · Test · TEST-1", out); self.assertIn("1/1 NFT güncellendi", out)
        p = self.durum("Ada"); self.assertEqual(p["Attributes"]["Durum"], "İptal edildi"); self.assertTrue(p["PermanentFreezeDelegate"]["frozen"])
        self.assertEqual({k: v for k, v in p["Attributes"].items() if k != "Durum"}, {k: v for k, v in dz.parse_asset(once)["plugins"]["Attributes"].items() if k != "Durum"})
        self.assertEqual(self.durum("Can")["Attributes"]["Durum"], "Geçerli")                      # diğer diplomaya dokunulmaz
        self.assertIn("Değişecek NFT yok", self.cli("--klasor", str(self.tmp / "Ada.jwt"), "--anahtar", str(self.tmp / "uni.txt")))
        self.assertEqual(self.chain.sent, 1)
        self.cli("--klasor", str(self.tmp / "Ada.jwt"), "--anahtar", str(self.tmp / "uni.txt"), "--geri-al")
        self.assertEqual(self.chain.acc[self.adr["Ada"]]["data"], once)
    def test_onay_verilmezse_gonderilmez(self):
        self.assertIn("Vazgeçildi", self.cli("--klasor", str(self.tmp), "--anahtar", str(self.tmp / "uni.txt"), cevap="hayır")); self.assertEqual(self.chain.sent, 0)
    def test_baska_cuzdan_ve_basilmamis_diploma(self):
        with self.assertRaisesRegex(SystemExit, "yetkilisi bu cüzdan değil"): self.cli("--klasor", str(self.tmp / "Ada.jwt"), "--anahtar", str(self.tmp / "baska.txt"))
        self.chain.acc[self.adr["Can"]] = None
        with self.assertRaisesRegex(SystemExit, "zincirde NFT yok. Hiçbir işlem yapılmadı"): self.cli("--klasor", str(self.tmp), "--anahtar", str(self.tmp / "uni.txt"))
        self.assertEqual(self.chain.sent, 0)

if __name__ == "__main__": unittest.main()
