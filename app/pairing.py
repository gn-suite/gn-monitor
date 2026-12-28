"""6자리 코드로 하는 페어링 (SPAKE2, RFC 3526 의 2048비트 그룹).

코드는 네트워크로 보내지 않는다. 가운데서 엿듣거나 태블릿인 척해도 코드를 계산해 낼 수 없고, 한 번 시도에 하나씩만 찍어 볼 수 있다.
인증서 지문까지 섞어서 확인하므로 다른 기기가 중간에 끼면 실패한다. 태블릿의 Pairing.java 와 똑같이 계산해야 한다.
"""
import hashlib
import hmac
import secrets

P = int(
    "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
    "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
    "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
    "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
    "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
    "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
    "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
    "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16)
G, SIZE = 2, 256


def _element(name):
    """아무도 지수를 모르는 그룹 원소"""
    raw = b"".join(hashlib.sha256(f"gnmonitor-{name}-{i}".encode()).digest() for i in range(8))
    return pow(int.from_bytes(raw, "big") % P, 2, P)


M, N = _element("M"), _element("N")


class Pairing:
    """PC 쪽 한 번의 시도"""

    def __init__(self, code):
        self.w = int.from_bytes(hashlib.sha256(b"gnmonitor-code:" + code.encode()).digest(), "big")
        self.x = secrets.randbits(256)
        self.a = pow(G, self.x, P) * pow(M, self.w, P) % P

    def finish(self, b, fingerprint, pc_id):
        """태블릿의 값을 받아 (내가 보낼 확인값, 태블릿에게서 받아야 할 확인값)"""
        if not 1 < b < P - 1:
            raise ValueError("잘못된 페어링 값")
        k = pow(b * pow(pow(N, self.w, P), -1, P) % P, self.x, P)
        return proofs(self.w, self.a, b, k, fingerprint, pc_id)


def proofs(w, a, b, k, fingerprint, pc_id):
    h = hashlib.sha256()
    for part in (b"gnmonitor-pair-1", bytes.fromhex(fingerprint), pc_id.encode(), a.to_bytes(SIZE, "big"),
                 b.to_bytes(SIZE, "big"), k.to_bytes(SIZE, "big"), w.to_bytes(32, "big")):
        h.update(len(part).to_bytes(4, "big") + part)
    key = h.digest()
    return hmac.new(key, b"pc", "sha256").hexdigest(), hmac.new(key, b"tablet", "sha256").hexdigest()
