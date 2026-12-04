from pathlib import Path

from dotenv import dotenv_values

from scripts.configure_local_auth import configure_local_auth


def test_generates_local_credentials_for_example_placeholders(tmp_path):
    example = tmp_path / ".env.example"
    env_path = tmp_path / ".env"
    example.write_text(
        "KU_LOGIN_EMAIL=ku@evision.ae\n"
        "KU_LOGIN_PASSWORD=REPLACE_WITH_PRIVATE_KU_PASSWORD\n"
        "OTHERCOMPANY_LOGIN_EMAIL=data@othercompany.ae\n"
        "OTHERCOMPANY_LOGIN_PASSWORD=REPLACE_WITH_PRIVATE_OTHERCOMPANY_PASSWORD\n"
        "EVISION_TOKEN_SECRET=REPLACE_WITH_A_RANDOM_SECRET_AT_LEAST_32_CHARACTERS\n"
        "KU_DATABASE_URL=postgresql+psycopg2://localhost:5432/evision_ku\n",
        encoding="utf-8",
    )

    result = configure_local_auth(env_path, example)
    saved = dotenv_values(env_path)

    assert env_path.exists()
    assert result.generated_token_secret
    assert len(saved["EVISION_TOKEN_SECRET"]) >= 32
    assert saved["KU_LOGIN_PASSWORD"] == result.generated_passwords["KU_LOGIN_PASSWORD"]
    assert saved["OTHERCOMPANY_LOGIN_PASSWORD"] == result.generated_passwords["OTHERCOMPANY_LOGIN_PASSWORD"]
    assert len(saved["KU_LOGIN_PASSWORD"]) >= 12
    assert len(saved["OTHERCOMPANY_LOGIN_PASSWORD"]) >= 12
    assert saved["KU_DATABASE_URL"] == "postgresql+psycopg2://localhost:5432/evision_ku"
    for key in ("MALL_LOGIN_PASSWORD", "BUS_STATION_LOGIN_PASSWORD", "GOV_AGENCY_LOGIN_PASSWORD"):
        assert saved[key] == result.generated_passwords[key] and len(saved[key]) >= 12


def test_keeps_existing_credentials(tmp_path):
    env_path = tmp_path / ".env"
    env_path.write_text(
        "KU_LOGIN_EMAIL=operator@example.test\n"
        "KU_LOGIN_PASSWORD=private-ku-password-123\n"
        "OTHERCOMPANY_LOGIN_EMAIL=analyst@example.test\n"
        "OTHERCOMPANY_LOGIN_PASSWORD=private-external-password-123\n"
        "MALL_LOGIN_PASSWORD=private-mall-password-123\n"
        "BUS_STATION_LOGIN_PASSWORD=private-bus-password-123\n"
        "GOV_AGENCY_LOGIN_PASSWORD=private-gov-password-123\n"
        "EVISION_TOKEN_SECRET=0123456789abcdef0123456789abcdef0123456789abcdef\n",
        encoding="utf-8",
    )

    result = configure_local_auth(env_path, tmp_path / "absent-template")

    assert result.generated_passwords == {}
    assert not result.generated_token_secret
    assert result.values["KU_LOGIN_PASSWORD"] == "private-ku-password-123"
    assert result.values["OTHERCOMPANY_LOGIN_PASSWORD"] == "private-external-password-123"
    assert result.values["MALL_LOGIN_PASSWORD"] == "private-mall-password-123"
