from amocrm.v2 import tokens
from amo import TxtTokensStorage, CLIENT_ID, CLIENT_SECRET, SUBDOMAIN, REDIRECT_URL

# ВСТАВЬ сюда свой code из amoCRM (тот длинный, def50200...)
CODE = "dfaafbdc1ab4565f0832125429d20a2b1f228b40db8693e006c1c323144d32d792f16c5f6dd3937c7c62e7355fbb748dab9eb6dbb75103aa398a97148690e685cdc374a3c8977f3b8afc2c2698e6d3e92a5f7052bab4db02660be03668bddbb0c5c359b3623279f0cb52d50929d52cb9438c0961e32f127b0e1fddecf01a1bc42f3d69c7ea3011764a7c6d7dfa9bfead3ba36f9f2b5afc6163749907b9c974163d829f0ad3bc6ee0485c4ad98a0d0ceff7d884f324a55f9dd2319b887a032a68dc99690fdc7bf8c058a7dac9f7526b6e6c49a2c9169626b4e63f2c340667ebc43f0fbaf"


def main():
    tm = tokens.default_token_manager(
        client_id=CLIENT_ID,
        client_secret=CLIENT_SECRET,
        subdomain=SUBDOMAIN,
        redirect_url=REDIRECT_URL,
        storage=TxtTokensStorage(),
    )

    # Одноразовая инициализация по code
    tm.init(code=CODE, skip_error=False)
    print("Токены успешно инициализированы и сохранены в access_token.txt / refresh_token.txt")


if __name__ == "__main__":
    main()