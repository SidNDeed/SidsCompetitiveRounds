"""The commit of each release that a test reads by content.

A release tag is a name for a commit, and a clone can hold the release without
the name: a test machine's lane has main's whole history and no tags. Each
release stands on main, so its commit is there wherever main's history is. A
test that reads a release's files asks git for the commit, from this list.

The list is closed: 1.41.0 and every release before it that has a tag (the tag
of 1.18.5 alone is spelled another way, v.1.18.5). v1.35.3 was published on
Thunderstore alone, with no GitHub release and no tag (docs/CHANGELOG.md, the
version note of 1.35.4), so the list, and the ladder check that reads it, cover
the tagged releases. test_release_commits.py holds the list against its own
digest, against HEAD's history and against each tree's own version constant in
every clone, and against the tags in a clone that has them.
"""
from __future__ import annotations

COMMITS = {
    "v1.18.4": "2869273587b12043739d9cc1fadcf385fdb4b7c1",
    "v1.18.5": "fa41c6db90315a897417d7047734d7157a48436a",
    "v1.18.6": "da43d57fa97e8deab4c88b7b114b5fba4a20bc60",
    "v1.18.7": "da43d57fa97e8deab4c88b7b114b5fba4a20bc60",
    "v1.20.0": "5fd1c4f78182017f7c36539196cdba929523979f",
    "v1.22.0": "3c719ccd3db1a6ec594434705aa0dce80b54dd7e",
    "v1.23.0": "6ed4c34d34fefab084c9212085045d4049b0478f",
    "v1.23.1": "40807fc527dd41bcf1bc1267ca87ab183e50d2b2",
    "v1.24.0": "c22cc32d4a0dd2b4f35a3e7c1557bf1a7b1fcebf",
    "v1.25.0": "415a65375e26244c36f97bb200e49f81fc8d0fb0",
    "v1.25.1": "395d7ef6e7bf636575e7767ec533d2e86abde403",
    "v1.25.2": "16f135741b043f6ee2f8d8350d4935f141d5c05e",
    "v1.25.3": "75b21bd4dcfc7588ee8478fa709a90dc4763aef8",
    "v1.25.4": "e1dab2a57d2f134000ee0198316b5ebe92449bb7",
    "v1.25.5": "7fb4e3db2ebffc78c7f8e456ece96586b7c1be30",
    "v1.25.6": "f6c13fbb012facaf9254e5f91d2baf1757b76fbe",
    "v1.25.7": "0e674340c19b7f1115200e0a03a741c3448a8132",
    "v1.25.8": "beaf0a02a9be13f39c755e792291260c035bff4c",
    "v1.25.9": "8de9ab00bb03b30bf90435928db2f8da65dab026",
    "v1.25.10": "b1cf882e8c8eec25ac01ffd4fa9276b86216b3f0",
    "v1.25.11": "c8c9ee3bd63889bb17637b66017c9c0a3f89967e",
    "v1.25.12": "77b927a05300554e73e4c6b00034e5e377ba5768",
    "v1.25.13": "934b668fb93ea548d528c8a099c781232434e724",
    "v1.25.14": "7f2e9aae44ddb68da1ed0d595b87ae988087d603",
    "v1.25.15": "15b6c31d5ad3ef55f4207b90ae6d3b624391ea5f",
    "v1.25.16": "a49fa6b636ac77b3af4f1acef0fc6dc3ac4d8ae2",
    "v1.25.17": "4e3b7f984ca259804a9e8992044b9c426ce205cd",
    "v1.25.18": "c875261aef1ce30629c6a16965bbfe81fe6ccb41",
    "v1.25.19": "2f570455272f88f378e414409dc3eca011fb1346",
    "v1.25.20": "2a415541b557965a570e9759f6574e0f8c818d2a",
    "v1.25.22": "cff5e796cf47d53ab49e949e73f7f9d9c67517ca",
    "v1.25.23": "3dcb7ff4b28fc980e4bb27f3ea1cb62a4c511e5c",
    "v1.26.0": "dd5441ba9b43d7e710dadd65cd2e48411675a70b",
    "v1.26.1": "21e9c4242ac5c18c3bad9cf8f5d2c6877bb825dc",
    "v1.26.3": "ef163e38db4463346e11127ad0cb30a5017cedf4",
    "v1.26.4": "3b06f118cbcc0dac4ba2467ca288818c03de5ddc",
    "v1.26.5": "a019f650fd3681e2123da22c6829e4eb27fa73ac",
    "v1.26.6": "37c65fb349cee253e0d65cb5ddf9f0be0b58dcc8",
    "v1.26.7": "ae081f9be85e73236b9ddc70f4f12f09f82ccea6",
    "v1.27.0": "68ecfe4dbb2704de43b660f900616385c95a4fe5",
    "v1.28.0": "7ed8aea95eea6cec3c554767d09796ecc903a263",
    "v1.28.1": "30212211c343377de7c54bbda6844ed624c382b3",
    "v1.28.2": "c5e562259e751ce72106858fd6332cab7d5be68b",
    "v1.29.0": "e2081282cba8d53f5f15eb97476adde040715504",
    "v1.29.1": "2fbcc2328b0994916295f92671f64192308e3cf4",
    "v1.30.0": "07f15193e77263bda227959f4cfe7936d06a883c",
    "v1.30.1": "5db14869a09abece507cd84bbbe95b6b9d3af4f8",
    "v1.31.0": "ac089ded4a4ab9552fc3727e73df3edcd0aeefb7",
    "v1.32.0": "0ea53bce93fbcabf49ed48da71fe02d89aa829ef",
    "v1.32.1": "64ee477947b28f982794130f3e5bde17622f3ee9",
    "v1.33.0": "a4ba09101616450533d977a397d4f7b9b965a760",
    "v1.34.0": "aed878564d88437e56c765457c4693c85d0182b3",
    "v1.34.1": "99e2d704406226d7eace580cd81dbe83671bc393",
    "v1.34.2": "6e2b58cf065a227e9c1deb2233699df0249d2ea1",
    "v1.34.3": "1641304b797d3946af8acf1981c164ba34267c37",
    "v1.34.4": "5d9f40fdab7393c2f6d77331578d1aa1b10fb70e",
    "v1.34.5": "f70b6c3f503300cef19bd6359f882dac2a8b86cc",
    "v1.35.0": "42484948b57e93830376d1db05df75bae580bb4f",
    "v1.35.1": "59b2eb258c478271c5888c5a2c64bdd583ed0e2e",
    "v1.35.2": "ab16afab5e4b4023803d10962878eb089d7e1ff2",
    "v1.35.4": "036284cd9f67792f479a5d697a6afa087a991ba6",
    "v1.35.5": "297d79046324c6db5231e1bf5776ee47a55497ba",
    "v1.36.0": "efa26d6d4d415bb6d618ce02360265b84e9765ff",
    "v1.37.0": "7599bd3d681eb7a526aa0748cd49fd4c5baf6f82",
    "v1.38.0": "be1853e2626a65e8c301efc925592254b39c5c1e",
    "v1.38.1": "b4d134984c520879b93abd920c7a690f98de79b0",
    "v1.38.2": "194a3f37c66982980036a7ddab75badf3e9897d5",
    "v1.38.3": "a29787392deeccb5778384aa44aeb8dd355c3622",
    "v1.38.4": "22c7d73e19d34c8f8f9ef20eadb08e59bc3f034e",
    "v1.38.5": "141c12d6ad2cf9d1963999c96f24925e8cc078db",
    "v1.38.6": "4c155aa260403205118f10a2d8176842e521dff3",
    "v1.38.7": "f9e7f6be31794dba10b1c1cb5b7d2a31ada6c85c",
    "v1.39.0": "898b8bb7462571888b7be506f1c91d79bdea9159",
    "v1.39.1": "a528f3a98082592e032aece0202d2098ee584880",
    "v1.39.2": "82718637ba3e4c47d5d732389e973c4a32a53dbe",
    "v1.39.3": "453c4639afd4b6d69c7212c1eadf658f18fd574f",
    "v1.39.4": "3d5b01c7561aef14f61c209a57841916c6f5516e",
    "v1.39.5": "a9b7b13b97b9277f4be864a6da849a441942f9fc",
    "v1.39.6": "f932d0812e8a6bef62a36032e514d71fbc1f134c",
    "v1.40.0": "6860ce56fefc11607a98ffe9d3bed5598f492d23",
    "v1.40.1": "4fdc821cc263d3b23dfc3d8456a05b91288eb3bd",
    "v1.40.2": "c4c4fc6e78e9a19c0ddfc1ce2499986e96c3c1f6",
    "v1.40.3": "97b3f632909c395ed10c0122d801973814921d4a",
    "v1.41.0": "2c905cddbe648d9cef3e228a423ed7de786b1c95",
}


def number(release: str) -> tuple[int, ...]:
    return tuple(int(part) for part in release[1:].split("."))


def before(release: str) -> dict[str, str]:
    """The listed releases older than `release`, oldest first."""
    return {name: commit for name, commit in COMMITS.items() if number(name) < number(release)}
