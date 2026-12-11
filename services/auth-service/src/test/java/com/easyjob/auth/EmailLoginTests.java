package com.easyjob.auth;

import com.nimbusds.jose.jwk.gen.RSAKeyGenerator;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.doThrow;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.verifyNoMoreInteractions;
import static org.mockito.Mockito.when;

class EmailLoginTests {
    private static final String EMAIL = "reader@example.invalid";
    private static final String INVALID_CODE_MESSAGE = "验证码无效或已过期";

    @TempDir Path directory;
    private final AccountStore accounts = mock(AccountStore.class);
    private final Sessions sessions = mock(Sessions.class);
    private final VerificationCodes codes = mock(VerificationCodes.class);
    private AuthController controller;

    @BeforeEach
    void setUp() throws Exception {
        Path key = directory.resolve("auth-private.json");
        Files.writeString(key, new RSAKeyGenerator(2048).keyID("test").generate().toJSONString());
        controller = new AuthController(accounts, sessions, codes, key.toString(), "issuer", false, 1800);
    }

    @Test
    void verifiedUnregisteredEmailCanReuseCodeForRegistration() {
        AuthFailure failure = assertThrows(AuthFailure.class, () -> login("123456"));

        assertEquals(400, failure.status);
        assertEquals("此邮箱尚未注册，请先注册", failure.getMessage());
        verify(codes).verifyWithoutConsuming(EMAIL, "login", "123456");
        verifyNoMoreInteractions(codes);
        verifyNoInteractions(sessions);
    }

    @Test
    void invalidCodeHasTheSameResponseForExistingAndMissingAccounts() {
        doThrow(new AuthFailure(400, INVALID_CODE_MESSAGE)).when(codes)
                .verifyWithoutConsuming(EMAIL, "login", "654321");
        doThrow(new AuthFailure(400, INVALID_CODE_MESSAGE)).when(codes)
                .consume(EMAIL, "login", "654321");
        AuthFailure missing = assertThrows(AuthFailure.class, () -> login("654321"));

        when(accounts.byEmail(EMAIL)).thenReturn(new AccountStore.Account(1, EMAIL, "hash", "读者", null, 1, 1, 1));
        AuthFailure existing = assertThrows(AuthFailure.class, () -> login("654321"));

        assertEquals(400, missing.status);
        assertEquals(missing.status, existing.status);
        assertEquals(INVALID_CODE_MESSAGE, missing.getMessage());
        assertEquals(missing.getMessage(), existing.getMessage());
        verifyNoInteractions(sessions);
    }

    private void login(String code) {
        controller.email(new AuthController.Login(EMAIL, null, null, code), new MockHttpServletRequest(),
                new MockHttpServletResponse());
    }
}
