package com.gneo.gnmonitor;

import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

/** 6자리 코드로 하는 페어링 (SPAKE2). 설명은 PC 의 app/pairing.py 에 있고, 똑같이 계산해야 한다. */
final class Pairing {
    private static final BigInteger P = new BigInteger(""
            + "FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD129024E088A67CC74"
            + "020BBEA63B139B22514A08798E3404DDEF9519B3CD3A431B302B0A6DF25F1437"
            + "4FE1356D6D51C245E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED"
            + "EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3DC2007CB8A163BF05"
            + "98DA48361C55D39A69163FA8FD24CF5F83655D23DCA3AD961C62F356208552BB"
            + "9ED529077096966D670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B"
            + "E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9DE2BCBF695581718"
            + "3995497CEA956AE515D2261898FA051015728E5A8AACAA68FFFFFFFFFFFFFFFF", 16);
    private static final BigInteger G = BigInteger.valueOf(2);

    final BigInteger b;             // PC 에 보낼 값
    final String fromPc, toPc;      // PC 가 내야 할 확인값, PC 에 보낼 확인값

    Pairing(String code, BigInteger a, byte[] fingerprint, String pcId, SecureRandom random) throws GeneralSecurityException {
        if (a.compareTo(BigInteger.ONE) <= 0 || a.compareTo(P.subtract(BigInteger.ONE)) >= 0) throw new GeneralSecurityException("bad value");
        byte[] w = MessageDigest.getInstance("SHA-256").digest(("gnmonitor-code:" + code).getBytes(StandardCharsets.UTF_8));
        BigInteger wi = new BigInteger(1, w), y = new BigInteger(256, random);
        b = G.modPow(y, P).multiply(element("N").modPow(wi, P)).mod(P);
        BigInteger k = a.multiply(element("M").modPow(wi, P).modInverse(P)).mod(P).modPow(y, P);
        MessageDigest h = MessageDigest.getInstance("SHA-256");
        byte[][] parts = {"gnmonitor-pair-1".getBytes(StandardCharsets.UTF_8), fingerprint, pcId.getBytes(StandardCharsets.UTF_8),
                fixed(a), fixed(b), fixed(k), w};
        for (byte[] part : parts) {
            h.update(ByteBuffer.allocate(4).putInt(part.length).array());
            h.update(part);
        }
        byte[] key = h.digest();
        fromPc = proof(key, "pc");
        toPc = proof(key, "tablet");
    }

    private static BigInteger element(String name) throws GeneralSecurityException {
        ByteArrayOutputStream raw = new ByteArrayOutputStream();
        for (int i = 0; i < 8; i++) {
            byte[] d = MessageDigest.getInstance("SHA-256").digest(("gnmonitor-" + name + "-" + i).getBytes(StandardCharsets.UTF_8));
            raw.write(d, 0, d.length);
        }
        return new BigInteger(1, raw.toByteArray()).mod(P).modPow(BigInteger.valueOf(2), P);
    }

    private static byte[] fixed(BigInteger v) {
        byte[] raw = v.toByteArray(), out = new byte[256];
        int n = Math.min(raw.length, 256);
        System.arraycopy(raw, raw.length - n, out, 256 - n, n);
        return out;
    }

    private static String proof(byte[] key, String who) throws GeneralSecurityException {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key, "HmacSHA256"));
        StringBuilder s = new StringBuilder();
        for (byte v : mac.doFinal(who.getBytes(StandardCharsets.UTF_8))) s.append(String.format("%02x", v & 0xff));
        return s.toString();
    }
}
