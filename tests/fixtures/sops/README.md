# SOPS fixtures

`written-by-sops-3.13.3.env` was written by `sops encrypt` 3.13.3 (built from
getsops/sops) for the age recipient from sops' own key source tests
(`age1lzd99...`), from this plaintext:

```
# Generated credentials
POSTGRES_PASSWORD=s3cret
# Comes before the token
API_TOKEN=two words
EMPTY=
```

The matching identity is public test material, in `tests/runtime/test_sops_dotenv.py`.
