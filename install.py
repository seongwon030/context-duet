#!/usr/bin/env python3
"""Install ContextDuet and review its Codex hooks before granting trust."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent / "relay"
V1 = {
    "SKILL.md": "7d6f3614d162eefcef81042133137f0d517d945f51f6549ac84373daf0f8bf14",
    "scripts/relay.py": "dd4fe3bc6cf651ac6f9b62e1b3a5ae20251d8731ad6cae73a1561e6fa6909079",
    "scripts/repo_state.py": "ed8ee8b37af9dc2fc03193afbb711a27dce86624c42bd141180bf3a22da59efe",
}
HOOK = "scripts/autosave.py"
V2 = {
    "SKILL.md": "cb74ec5e41dc30cc7353f96c4d5739952e217108a13398136f0dde46c97c5278",
    HOOK: "e78adb3c14c7ac9b3652c3ca2f84d0398182cac80b91e2972037e5479d8edb8f",
    "scripts/relay.py": "ec1cae06df569abdc1204f1fa51563cb42aefc1d4ca384dddef97037ba236f4e",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
}
V3 = {
    "SKILL.md": "021c2207ff3edab747f36cd9c7cd1b07ab90f324f1cbc1b23f91fdea9629a1e0",
    HOOK: "826dd4e697eadfb5c6c7d625b794585875418396edb467e6a1fede6c7e39384e",
    "scripts/live.py": "82bb628f607fdf06930c2a8e612790a74a50abe7f5e984d57bd43b0ed986875e",
    "scripts/relay.py": "3cc65a4ca74bd723bb85f5714a6998a536f48fda9b46a94443c628d33cc13ac6",
}


V31 = {
    "SKILL.md": "e2617e6ec354c77b43f2868881b8c407fd2a1debbe77c645cce662abe8740f33",
    HOOK: "f6daf3626a33d615fbb54f5e284eab687304960876edebc0777293fd70d41c01",
    "scripts/live.py": "f4055bdf40a2cfc979386ceffd6c5967c1417df682dbade41c56e0cab84da204",
    "scripts/relay.py": "bdfebf606fc7707a52e7cdc5d2701d7818f2fc5c08e748df414b832a610e7fc9",
}


V32 = {
    "SKILL.md": "fca3a1d477db46fd37effece5d4a5b1b5f5f1633444c30407f3ea1344d709b5f",
    "scripts/autosave.py": "0d882f0849d2c6c20312eb098550d847818d680f1d706bd7fee4a5f5de8965bd",
    "scripts/conflicts.py": "f7515d01507d123cf58b518baa00866b7db4b7bd594ce4d5e544963484df94c5",
    "scripts/live.py": "b82e168186868863091f7e132ac61522284465d9c1a21818bb69c37a1c3c533d",
    "scripts/relay.py": "5c23a14a45c52412e331b60b05bb354c2186619d9a9f1138472610f62d2fce3e",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06"
}


V33 = {
    "SKILL.md": "e0f4b023abb2c78e49845ec1217d44da2cf21e3912c92dd26b18add399d99208",
    "scripts/autosave.py": "5f484618e8ae8d71244f4088adcb2cbd48c080702c84f5663e617d62430b09c5",
    "scripts/conflicts.py": "f7515d01507d123cf58b518baa00866b7db4b7bd594ce4d5e544963484df94c5",
    "scripts/guard.py": "0729f82dc3ee70aa2a70c35a60fe32dfd626fd1ff83864e2e8cd72c4464a4d3c",
    "scripts/live.py": "4718e4260c82b89087107791ddc9fa8dc3d6d2c3f996021b9a2b664a5525d893",
    "scripts/relay.py": "c21741388cfdbe477d27ccecabdf3317e5ec92e8ed20114bd8f81d3bf33de4fd",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06"
}


V34 = {
    "SKILL.md": "5e4038fc38460e58ff2390e2532ec7d5df49fd684aaf590f26a5e58389206614",
    "scripts/autosave.py": "a5414c7b2dcc926de66ead14f6da333e378045f6ee5da97f9640ec62e2d4ccd4",
    "scripts/backups.py": "bc7f24dc34ab92c931565c2771ca5778c94f5f3b8f6c78c525713f99f043ab1b",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "88850e4cf529df152a0502e412b52e53be9d89800088c6527ded9ea59b2c2ca9",
    "scripts/live.py": "4718e4260c82b89087107791ddc9fa8dc3d6d2c3f996021b9a2b664a5525d893",
    "scripts/relay.py": "c3f9f56cac2d49eb15dff0f754b01652124d97c7968746aa52460473ccc8c8d1",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
    "scripts/shell_targets.py": "5b31baa5e9ef10616e362da5149508ec907f4738313d3883f2dad1f3161e0d13"
}


V35 = {
    "SKILL.md": "c52e0c2c674f9dec3c2cf1bfc771f200243206dd7c0eae0da1cde3e6c16ea89c",
    "scripts/autosave.py": "3497ca36674f8365d7f302fa28a2735cc471ee2d54cdc3507c6953dc570bd16d",
    "scripts/backups.py": "bc7f24dc34ab92c931565c2771ca5778c94f5f3b8f6c78c525713f99f043ab1b",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "88850e4cf529df152a0502e412b52e53be9d89800088c6527ded9ea59b2c2ca9",
    "scripts/isolate.py": "51d606aad1b72f0ebf88f990c49b8804633c8dc38828678efa196d665c049465",
    "scripts/live.py": "4718e4260c82b89087107791ddc9fa8dc3d6d2c3f996021b9a2b664a5525d893",
    "scripts/relay.py": "7b6f4b17808b7835f5b792e05ae39cbceb3bf545bac8c60c5f26691846652521",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
    "scripts/script_targets.py": "6c365cc74ae32a4ab72225c227924e2a5ae01c723f73ba9da8ea83746a513f78",
    "scripts/shell_targets.py": "c90cfca404da8bf1904dcbbea2d8f60501533d8924dc4327ac3c8fb7685fe810"
}


V36 = {
    "SKILL.md": "444657be595dadf85a391184612fc47d61f3e303753167377f5bd2b8f0896584",
    "scripts/auto_isolate.py": "9329c8954b11543c361000372646230eab91b7fdaeabc7a59791dda8231d513f",
    "scripts/autosave.py": "4823b6eaa7e3820406a60e9b266a156331be666e49037dc89c20b9f727dbbe98",
    "scripts/backups.py": "bc7f24dc34ab92c931565c2771ca5778c94f5f3b8f6c78c525713f99f043ab1b",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "88850e4cf529df152a0502e412b52e53be9d89800088c6527ded9ea59b2c2ca9",
    "scripts/isolate.py": "f69645059d11e3c2ad86e786c89bcb7055fae552fa72cfa97f27091492876a7e",
    "scripts/live.py": "4718e4260c82b89087107791ddc9fa8dc3d6d2c3f996021b9a2b664a5525d893",
    "scripts/relay.py": "03a76f4e6c9ed3b3e407c6c78a924baf0c9f25efbd99d4a81b8497faee4c84f2",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d"
}


V37 = {
    "SKILL.md": "4cc5072b421f4838f930637bad0cabab7889bf7685a5552045079b4af97f15e2",
    "scripts/auto_isolate.py": "aa4a6f9b114088c9eb1da5ea542a022a6b3e25675cc171ac7ca8ea0f27bc2877",
    "scripts/autosave.py": "a861907431496cd3e10349a58c24ddb81e51bac5e6ae50e8b7ff642e449a4809",
    "scripts/backups.py": "bc7f24dc34ab92c931565c2771ca5778c94f5f3b8f6c78c525713f99f043ab1b",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "59e09b651e400f2c7b59897088d38b13d18865ea89f51845f40015d933eaed20",
    "scripts/isolate.py": "723e6ec2fc46a1e1ed07f214d7e69cb53fbad8d88d7382eaa0419514f2c3b3f3",
    "scripts/live.py": "2a2261360c1ed168a02924a29119b0acd1490eecf7b52fd1d449dac70099379c",
    "scripts/relay.py": "bcf3a5b0f70bceac752c808d5cf274c43aaf578327c9a1e1951b4a94eb4ea4e2",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d"
}


V38 = {
    "SKILL.md": "0699ea3f277f3bc775558bc716183465e147ebb7c3a0c2b9c8fcdc0541312e01",
    "scripts/auto_isolate.py": "539b0e6ee92c272f0c468a623a569874d8b65d66ef06ab5dcbbee459f9704656",
    "scripts/autosave.py": "2e69c85dd071523125403407ec3d0330fe01fcce1f05c84e633fed5407bfcc7c",
    "scripts/backups.py": "b293fed01992699dc880a0ec96aec6e5797337bddbb9bed6add3b0cbd2a87243",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "59e09b651e400f2c7b59897088d38b13d18865ea89f51845f40015d933eaed20",
    "scripts/isolate.py": "723e6ec2fc46a1e1ed07f214d7e69cb53fbad8d88d7382eaa0419514f2c3b3f3",
    "scripts/live.py": "2a2261360c1ed168a02924a29119b0acd1490eecf7b52fd1d449dac70099379c",
    "scripts/protect.py": "a8e89c3e8bd04401e94bb18626de4e13f313107f14804507cc9f85a776fc20f2",
    "scripts/relay.py": "60ab6c52e93b1bb2be177b536689402888433f343edc9836bd629b8817bee9f2",
    "scripts/repo_state.py": "bfb9b3cc1f93fcb86928c8958457686cff0956d0e485fa42d0ae2d5f78d29f06",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d"
}


V39 = {
    "SKILL.md": "53dba857046cced93a957b3f97b04b605dbdd3092473655bbbc080bf2864b3d3",
    "scripts/auto_isolate.py": "d8f529da2484439fee92a356aeae05c0f2545f0935387617b006aa7793fbf393",
    "scripts/autosave.py": "2e69c85dd071523125403407ec3d0330fe01fcce1f05c84e633fed5407bfcc7c",
    "scripts/backups.py": "77664ebd587ee3dba59094fbccd2126eac11a11efdfc2c2d12357ef8504c5fea",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "59e09b651e400f2c7b59897088d38b13d18865ea89f51845f40015d933eaed20",
    "scripts/isolate.py": "df9cb41ef01646c50f033b7454de9bb7d8eecd74cf5be7a527b7837d7bda5d80",
    "scripts/live.py": "2a2261360c1ed168a02924a29119b0acd1490eecf7b52fd1d449dac70099379c",
    "scripts/protect.py": "4d8f25b13d74ae065ba7cb38af9d918410b5278da1ebb250109e5aef361cfee1",
    "scripts/relay.py": "559b43b66de89141e37e51e68b38b3e236277054988b2ed19a7d3c91a1a9d874",
    "scripts/repo_state.py": "ad58a63c194c8dd39ca6c83f058e76c536b40784de37745691b2e90df76e13c0",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d",
    "scripts/writer.py": "6bd496e972bc6307ab44f89b26499007951424644baee4ab42ce86739bc1cb2a",
    "scripts/writer_service.py": "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec"
}

# Last release under the Relay name, before the ContextDuet rebrand.
RELAY_40 = {
    "SKILL.md": "0b12b8613b94b31c507e03bc7d23add411364852a252016b38fb6cdea98a6e4c",
    "scripts/auto_isolate.py": "0ad527cfba17b41a6c311ebcdc1aa95d6d6b41dd9a120864ccdd771c398807c4",
    "scripts/autosave.py": "b5c26f304bb9685f477c865c2ba4f4380a69a95e5074a39088836255fadc71e7",
    "scripts/backups.py": "4bb7184b6e0bb25fdd55ddb5ab56871aebc0e5819737c0941223342a29f2ec9a",
    "scripts/conflicts.py": "eeb7d7115e17bc4780b3d0267c646b7778d59a1780626c1b417396ec1ce04566",
    "scripts/guard.py": "50fa56da2e2a9a6980e51e2fd47985342752faa4054e51c199080fb96e59cfbc",
    "scripts/isolate.py": "cc70de6286b13f4f785877343773e64548d1130a71b7156b8c6ec7cbbc0d8e82",
    "scripts/live.py": "2a2261360c1ed168a02924a29119b0acd1490eecf7b52fd1d449dac70099379c",
    "scripts/protect.py": "0105f7073c8646a460279b793bf6b3b26a37e1f9be10c609f22e37c8b7e04961",
    "scripts/relay.py": "057732c03a2a2dce4997070787a66c60cc94e9751f20ce813c3c2905e7f94314",
    "scripts/repo_state.py": "ad58a63c194c8dd39ca6c83f058e76c536b40784de37745691b2e90df76e13c0",
    "scripts/safety.py": "0e8100626e8f42443ff8c611ce2866dae42c8761a01f14d38818dcc5fcb65fe8",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d",
    "scripts/snapshots.py": "775f106074103f9f50ef505ad2fa2b2e68562995a7a37b4100173c68c567d10f",
    "scripts/transaction.py": "80298cf787afed9f99a03840639bd8375787a352463837d88e16f24d7e442177",
    "scripts/writer.py": "c5fb7671d905ec87fa0e769b6fbca8d6df71e511400cf6b95539b47e459294d2",
    "scripts/writer_service.py": "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec"
}


V431 = {
    "SKILL.md": "98f0f4d8062a2d82496c4f00d0a3cf78a612600d252609e003f6f36b05aff7c7",
    "scripts/autosave.py": "a78a9e1790aa0491ae8476f65138772fbf7b8b8e3883a16e9ef332623aed19a9",
    "scripts/duet_mcp.py": "530f278c4ab0c8da09e7b24dc4a5ffade5512906b674029439182b2ca5a492e9",
    "scripts/relay.py": "e7420de7a85b4d33554a85f3cf3d60d7021529a3599f30ace3c5a06680c7110f"
}
V430 = {
    "SKILL.md": "c48a749174706a81dbb4381c281eeadfd0c8b3f3a615701443929ee8bce1d30d",
    "scripts/autosave.py": "1316f3f89c06631300eec8b0d754511400bb85c6db829ca3e9fa2f692f39b5e2",
    "scripts/duet_mcp.py": "25581aef87e128c4a8a426916feee075d401acb2f08ae790f96baf1f875a2fa2",
    "scripts/live.py": "d71f8ace31b96127ad2f9c52ba4cf52c5461c25e908c5676376eafbe7faff93d",
    "scripts/relay.py": "14f42f2a67fc6bf3d23da8dcea90f0e58ac5d01efa581a28df90e5e761d747fd"
}
V422 = {
    "SKILL.md": "9ff0a9dda0674aa355208f00e64d4c96677b587626170d3b2c39dca2240f6d78",
    "scripts/relay.py": "dfc670ad35f396f5d2d10365c252b7d90c2761686c0f5b6408f4e16478d9e8c7",
    "scripts/autosave.py": "f8e0813fae016a46b4010e5505e371b508c57813948f6e792174f476bddfb0cc",
    "scripts/live.py": "e7200b6bee0bae1a7ef32f630bba864bbc9c90bedd67b7ddad91170041aa53e9",
    "scripts/backups.py": "a84b778132d655e82e6f331829f68ac359c8c3fcfab6a1a32b6f0e552d775ee4",
    "scripts/conflicts.py": "45f4dad2981dee8484bef071de6946a6bd7fd26d490357d567e7f3da3154bc42",
    "scripts/auto_isolate.py": "45ddc5674c4a10cc1bdb1927c8900561277cb4c5b762f888ff26428afc105e3e",
    "scripts/safety.py": "017031ce60f6f3157fbe734c33a27e0ca75da1b92bb854f8369c728bf04638a2",
    "scripts/snapshots.py": "775f106074103f9f50ef505ad2fa2b2e68562995a7a37b4100173c68c567d10f",
    "scripts/duet_mcp.py": "f15712d09d94809ea4bd9326bf0899014fec8be068dc2122d8288e36d3e613d3"
}
V421 = {
    "SKILL.md": "0ba8e7a9200aa7ff5988cc2e0b57b8dd15da0b52ef806a43eb753970ab3d2907",
    "scripts/relay.py": "8bd0da015d3820a852ab3c99252d83c0b8ef02f4091b8592e8ec9b9348a97106",
    "scripts/duet_mcp.py": "2c157892d235188242ab1f39799e75ea7f67785e1b1276b8b2764d77c24b26a0"
}
V420 = {
    "SKILL.md": "e8ad64ea3c0305ba97e4903dc973e19902fd5cbbdf2edfe9c2259507c904ed4f",
    "scripts/relay.py": "9140c6c17bc98b2812f974afdfb7df1194a5175ea3ef2f1359ae03f177bc52c5",
    "scripts/duet_mcp.py": "58de559605ea220711bcf3b5637477ab66ffe215cf23a462b725c66f447a71ec"
}
V410 = {'scripts/relay.py': '601feeb0fed8ef55a92361410d1423c1e00abf94d4ea82eed793c98c782ecb7d', 'SKILL.md': '73464408a88b24b1065c96cf3acab3194a13389dfd9ea69e56bee5234b75f83f'}
V401 = {
    "SKILL.md": "dae901fa07c022ad1b3c4a6a91281e8d20445456e850f154a60081104f269d8c",
    "scripts/relay.py": "f7c88795668b9bbbce6800e35223319a27a6fda6abad5ae716c3f40034b52e6e"
}


V500 = {
    "SKILL.md": "e1cb0d88e5da31de580bdd5cb91a8527b23013df0463b0cea4d79c9c6d399d85",
    "scripts/duet.py": "d2bddc6bebcb8001824bb38636e0fe68f9dbced97c1718b5edff2f4ec1555c07",
    "scripts/duet_mcp.py": "2d5df3ad7a60d2686b823a91e957ac0d139b43b2fd9bfe42e71692dd1f0d1fe8",
    "scripts/duet_server.py": "91304d9407860b9d083b63ab0aafd67a07ddf8d6ba4dc6e9d29346667a2db2db",
    "scripts/duet_ui.py": "91284e1f04e3537af78b9fdb30fe5d2bbab1b8f89476dbe93c6bb87a5d01a958",
    "scripts/relay.py": "2ddc0253aed654386243107c654247133bc2064a523c78e2c56911742a2c85dd"
}


V531 = {
    "SKILL.md": "46a33b6d79947c734806d283a3ffe37d23ff8ecdded625d1e8bde15c48e1569c",
    "scripts/always_setup.py": "e5171ac0f127f7133ed6d5d991f2f8f250ff0a6811bbaeda4177ac50c0b6b0b0",
    "scripts/duet_mcp.py": "4d51edfd1b15533a2a5d0a0fda7507459115d99a68aa78180d5247b6f7f9c62a",
    "scripts/duet_ui.py": "41ad3a82c2ebeba78f0ca6afeac6bf5f020e074dd689b71aebe4ec55b1566d9c",
    "scripts/relay.py": "6b229cb8b8b23e338d96479eb3f209881390b84cb0a6f678d0b35edba046e616"
}

V530 = {
    "SKILL.md": "ba5d6b83edfb539b03f806bc4e011260e967b4e5b1ec23776471c9b5d2095bc6",
    "scripts/always.py": "85b86c871bece104e9e1f2e45b22a60db791c2ee371e6d1459d76506334c542d",
    "scripts/always_setup.py": "16b4507231ab32983ee7b82befa8ae757095ca4382df229b2b2f122eee7a08ec",
    "scripts/coordination.py": "ce421df865bc0f65a29c71df68ea061c6bf4600735548749d19e90721c45c8aa",
    "scripts/duet_mcp.py": "ce4e364f5d45bb6e576704c94ece1a92f9589f10ff182cabbf248b1e4deffa8e",
    "scripts/relay.py": "677c758aa794ebd8ab38f98fbed0fcbcbfb12ebde5f9c523f4b52358d03312f1"
}

V520_PATCH = {
    "SKILL.md": "6ce8daa61164965baf5aa13b65c9d515fdf301c9442e66b2465c8f1aa49513c9",
    "scripts/always.py": "24ec646edf6d2c049df42e611d833fccb9ebcfeb76c0aee4aa401b73b77dbba3",
    "scripts/always_service.py": "5aa1596ea28928497386c715c9256d555310203efc2cc6fff54c4c2141bd512b",
    "scripts/always_setup.py": "3fc23dc1c100f9d3fd2b7f43526889322015e54694e48df713c7e088ec9961e0",
    "scripts/autosave.py": "852d253af20b3cb79c01c10397bf944ed038b2587fe3806829cfb46ae5d4f584",
    "scripts/duet.py": "745c470f40082793f629bf09907cd8535ebd0af5a3627167bcb23de752dfde97",
    "scripts/duet_mcp.py": "dd76b617b2c5c42d65d432f0ba3a1511fb5bec9f4af6922cbaa3e1a305151343",
    "scripts/duet_merge.py": "8b87c9ba94754f29f3cb75f47190c626478f7d96b99b8e33d906824b0bf693df",
    "scripts/duet_ui.py": "eaecbf4aa51b78abefac0be496d056dd80d10b99efbf8ab614c0f0742a84ef14",
    "scripts/relay.py": "0cce9fb93b6ad7be248120d7e2b39ba21e8b9c98e39ba9629f6942b17f04a506",
    "scripts/safety.py": "f587e91bd89535c98e7cbfe9180d17883af20a34a9006d8134b13d595c633183"
}

V520 = {
    "scripts/snapshots.py": "bad479d9b0a7f28b30c0b2fff430830dbaf1e36352b683301e818e2bb0bf54b6",
    "scripts/duet_merge.py": "1c84567784fce6386e36041db614cd010f70193b9343da04aa0e0a0267140fd2",
    "scripts/safety.py": "aa25b7b02e1a296db4a6fd35190d1978c93c516f031f71bbfd423e90c0895644",
}

V510 = {
    "SKILL.md": "552170594a1303d8102e2e23631fa442d024a7a417b6c5ae50801985b40548bc",
    "scripts/auto_isolate.py": "b1a3864a8d060236f30d7ca755e7bb0240e588ad8f4eddb05b5c97232a0de968",
    "scripts/autosave.py": "b378693a66402d805916c9a2a01fb2b1b187eaf1463d41e95c20d3a0ca8ebad2",
    "scripts/backups.py": "e756d84b2fb3731f87887732a3455e96cbd2a2ba38083baace2c28c3b66fdccb",
    "scripts/conflicts.py": "6cf15154ecc8e99f87401cb30f4b8af7bb3248e1c750388e853c94af2e502102",
    "scripts/duet.py": "ec8ba9bd8b6eb516f6b1c443a7a86facb7112f30bc84cbcab4be3d0018403f1b",
    "scripts/duet_events.py": "0b04ed7eb852e77c97f5c301bdd20653ba08ffa92db60f1cf83d8d7bdd44b913",
    "scripts/duet_mcp.py": "72958770d813d70783cf580a3e5c70a1ab4fbf1763bfe110724b1f66cedc2ecd",
    "scripts/duet_merge.py": "9db9b4025431a3529289ce922bc28c4009fee31bfc7132f25ef874b2743cc32c",
    "scripts/duet_preview.py": "cc1c6853c261df4aa632b50ae6bfe4da6d1cc1d647c416c986f32ccae39688cc",
    "scripts/duet_runner.py": "7e17136fb387face1ad1f5f6b0638e2c18be9354dbe676c938d98c7e755009c4",
    "scripts/duet_server.py": "bd64c22b574ecfc0ec088006d72af1ac7d406ecff9e108eaeae436a7f60fbb88",
    "scripts/duet_ui.py": "cfffd0ddf7b2464611a6d0bfc6ce1cd31126acf176472ef8ee98dd37c07abb49",
    "scripts/guard.py": "ff39a457ff1fd738c9aca67214d625b71de3d4862bda1cb6849dd80bf87ce2f5",
    "scripts/history.py": "701df2c1685828190a6a49305d6ede46be1d658f1aa317d58e65afc33ca3b93b",
    "scripts/isolate.py": "cc70de6286b13f4f785877343773e64548d1130a71b7156b8c6ec7cbbc0d8e82",
    "scripts/live.py": "d3d8d74020e602023da3266b6ffa9fce60781c244a022e43dcc8c1000071675f",
    "scripts/privacy.py": "0d9abb5ef97dd9b7d17df1c96cc580b3a1f78aedbd9a4debdf62f8817ad377ee",
    "scripts/protect.py": "61afdbc992d7aaf7aa1f9c8ed1318671504415f057f1b7e2172b1ba80562448c",
    "scripts/relay.py": "0075b9dbfdcaa4d4bab8e42d3397393d9eb272a46cef52e14a1fca46bd25877f",
    "scripts/repo_state.py": "436be1abb18e0c70c8b3cbacb43e97a03a720c4635794c141d24bb4334c6982c",
    "scripts/safety.py": "aa25b7b02e1a296db4a6fd35190d1978c93c516f031f71bbfd423e90c0895644",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d",
    "scripts/snapshots.py": "bad479d9b0a7f28b30c0b2fff430830dbaf1e36352b683301e818e2bb0bf54b6",
    "scripts/transaction.py": "0eeaefc68a43505525a2c64a87563951d41a2edd766c12ebab980d4af531e170",
    "scripts/writer.py": "299dfa8a40692cf3b1f0f1ab09f6e0d4526034a817e8df095031b5e1e648d43d",
    "scripts/writer_service.py": "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec",
    "web/preview.css": "2ca0e0d36450fd2deb33635245fedaf99706d5e3a53581b99c460d1ff66c0ebe",
    "web/preview.html": "7c2328e332aa39bdb89f0caaaff81186d287287a49805cc86414602221e8e032",
    "web/preview.js": "db3a3ef12aca2073f147c34ae42d83850610579547f81645fc642de857ed3b5f",
    "web/extension/bridge.js": "f8196e17004e938fa98e7329a82624168bc11289836eb6b0723b47b9a157357e",
    "web/extension/manifest.json": "7b2e75e4e1ddf7cae6493da6d5440905e1011a9a8a24bf1a112f0d2128f6ae9b"
}


V532 = {
    "SKILL.md": "9062db410bc910a8c7fc3477716abc766d9ac6fe743bea98fe804b72a8d92e5f",
    "scripts/always.py": "954178324a3884f6b3f89345dd674d5acef1148c48067c606ff64fc0cf9668f9",
    "scripts/always_service.py": "cf955c5fee8b1edb053acf8ab7ef52da22312b9d9a371632d5798ad593f376e6",
    "scripts/always_setup.py": "4c85d058272f8ae0bb410351859f42fc3a9fbb256ed5a783e5fd56b1d18d7469",
    "scripts/always_shared.py": "80d8c907fd15aeff9b7bb019ca1f15f82f387e7d67018467377c914cb031fd42",
    "scripts/always_web.py": "57fc395fdfef9ed8a16ff57f7c55be36663edf845da3a3bb8acb5452665c13c3",
    "scripts/auto_isolate.py": "b1a3864a8d060236f30d7ca755e7bb0240e588ad8f4eddb05b5c97232a0de968",
    "scripts/autosave.py": "8de795937fbe60b1f828df00b6205bfe825d93cde9134565c65b7939c05b893e",
    "scripts/backups.py": "e756d84b2fb3731f87887732a3455e96cbd2a2ba38083baace2c28c3b66fdccb",
    "scripts/compose.py": "15fc873b0ef18655b6009da729b280d518da82e6e023c959e8e2cc6f555888cc",
    "scripts/conflicts.py": "6cf15154ecc8e99f87401cb30f4b8af7bb3248e1c750388e853c94af2e502102",
    "scripts/coordination.py": "e6a83b158e7750cff0154b94fb134ec6de76e63f299ab1997aa3a74daa37ed2f",
    "scripts/duet.py": "9d69ed320df057c101ccc69d593a61bfca35fa555343e958930c853181a9bd38",
    "scripts/duet_events.py": "0b04ed7eb852e77c97f5c301bdd20653ba08ffa92db60f1cf83d8d7bdd44b913",
    "scripts/duet_mcp.py": "9b4c7fd5583c01e6d4bef63cd64d082888ea633fc538ca552668b8bf9d9f02b7",
    "scripts/duet_merge.py": "d37e07b60cea3783f2450c532adcbf5e108ffe1b19353e36b44b8a7f5ed9f779",
    "scripts/duet_preview.py": "5dd313c03bfd6a9a8bc02e930ccbf2b3882a62325e9fb7f5b33b3de222af57e7",
    "scripts/duet_runner.py": "7e17136fb387face1ad1f5f6b0638e2c18be9354dbe676c938d98c7e755009c4",
    "scripts/duet_server.py": "3d1cf404642d1869d1770bd166288bb13da45cb3ce9abc74e4f2bcecaad5b4f4",
    "scripts/duet_ui.py": "fac5157a39ba420d7a649f1625f047b8344bb676db3ef39745ac8c746614693b",
    "scripts/guard.py": "ff39a457ff1fd738c9aca67214d625b71de3d4862bda1cb6849dd80bf87ce2f5",
    "scripts/history.py": "701df2c1685828190a6a49305d6ede46be1d658f1aa317d58e65afc33ca3b93b",
    "scripts/isolate.py": "cc70de6286b13f4f785877343773e64548d1130a71b7156b8c6ec7cbbc0d8e82",
    "scripts/live.py": "2d8ceaa6e488a1b6821fe6339c9df580611efdf1edbab072daf83a89d0dce299",
    "scripts/peer.py": "faa2f13fa5fab3b61a22d926b9e8f8a0b9a38b6f75db291a87e8af81ecdbb0bb",
    "scripts/privacy.py": "0d9abb5ef97dd9b7d17df1c96cc580b3a1f78aedbd9a4debdf62f8817ad377ee",
    "scripts/protect.py": "61afdbc992d7aaf7aa1f9c8ed1318671504415f057f1b7e2172b1ba80562448c",
    "scripts/relay.py": "43e6cbc5e8ccb859e8bfb7f4f16397a17e579db3243164dd35a2f3551ea1a625",
    "scripts/repo_state.py": "436be1abb18e0c70c8b3cbacb43e97a03a720c4635794c141d24bb4334c6982c",
    "scripts/safety.py": "c0ba29874c50216e9a7ac3dd6058bdc1e3bd6247ed21edf35b89015b0c5d34ea",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d",
    "scripts/snapshots.py": "4f342318efc73b025591272e49fa9a96be435aabd928efd2f1b2847ce9b4eb7f",
    "scripts/transaction.py": "0eeaefc68a43505525a2c64a87563951d41a2edd766c12ebab980d4af531e170",
    "scripts/writer.py": "299dfa8a40692cf3b1f0f1ab09f6e0d4526034a817e8df095031b5e1e648d43d",
    "scripts/writer_service.py": "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec"
}


V600 = {
    "SKILL.md": "02481fc6cc03787ae9819399b330d67d0a9f38e3df4d183eec6a15e54c2f6bc4",
    "scripts/always_setup.py": "ee18850e84b0675a64d059b2d6824605d62c9c89fc9406854f5f9c5a5b8cef82",
    "scripts/duet.py": "aea544e5a0fbfad1b861bbe7fb1fc22cfbe48db23b5331d2fc38ab446c857c51",
    "scripts/duet_mcp.py": "cc47e9111f06819b6c30828f2ff3c82dbbabce17bc33dd5bea9eecb35f9385d2",
    "scripts/duet_merge.py": "7e4ffe051dbf8b7f027d3ae3ce2687cf2aef998438a22df69fa789e7ce587c05",
    "scripts/duet_ui.py": "46105f1f6aba581487813aca89004dcff4968f0ea3c7488d77e100c23375769b",
    "scripts/isolate.py": "133abeca0cf16b64915db2e234e71dcbdedc7dd530e63c3d7d718ebd36fa4006",
    "scripts/relay.py": "c4599d1f8108b2df2c0ccbfa11eea46d29c00b3566f565212d35992a70f71c98",
    "scripts/safety.py": "056113948209aea0abb45067f99e9574a08d4d28eaa98dbee6621afac72a1cbd"
}


V610 = {
    "SKILL.md": "a574d29a0f2fe3cebe2ea7b7a16db00591692e682faa8a0da47a5fbe0a0d9d96",
    "mac/Menu.swift": "069abaac5a7936a92306313838919c1b9505a30c3589bd74f18ab8960b5d2e7a",
    "scripts/always.py": "469c1d2c4a689642315096794b9f47fed9ace957dd4826b8e08554b7d7419446",
    "scripts/always_service.py": "8eb2b6210de9cddace5e1529fdac30f3385509bc7b5fe60b1ae19dbee3f5a666",
    "scripts/always_setup.py": "5ec22b8ed60945e1f4034b4047963335539aa04ac4ccf572a54d8a528e413903",
    "scripts/always_shared.py": "80d8c907fd15aeff9b7bb019ca1f15f82f387e7d67018467377c914cb031fd42",
    "scripts/always_web.py": "57fc395fdfef9ed8a16ff57f7c55be36663edf845da3a3bb8acb5452665c13c3",
    "scripts/auto_isolate.py": "b1a3864a8d060236f30d7ca755e7bb0240e588ad8f4eddb05b5c97232a0de968",
    "scripts/autosave.py": "8de795937fbe60b1f828df00b6205bfe825d93cde9134565c65b7939c05b893e",
    "scripts/backups.py": "d3e531dbc59b8850ddad7f591332cb093bea7851b27683830ffa21700f9e94c9",
    "scripts/compose.py": "15fc873b0ef18655b6009da729b280d518da82e6e023c959e8e2cc6f555888cc",
    "scripts/conflicts.py": "8f56554ce4ca1565ebbab04f142fdbbe59dd6af995dd307259a71acaa49a96ad",
    "scripts/coordination.py": "0ea393c66a45ef894c5c8a02dbecf68a0f356952b638ff0234fdbf5b9b434f5c",
    "scripts/duet.py": "63a1659602a430f4330702ecdc4f40414d577f6c0aee70765ebe32384c90afca",
    "scripts/duet_events.py": "0b04ed7eb852e77c97f5c301bdd20653ba08ffa92db60f1cf83d8d7bdd44b913",
    "scripts/duet_mcp.py": "5a68468e73aab7f087f641d6da62c4b18187dd52bfe5df8ba650e2173c822adc",
    "scripts/duet_merge.py": "93dd48896268d7e3dd12a53f6b00949bc9996b5dcdbe5e66f4c8ddb1ff58d382",
    "scripts/duet_preview.py": "5dd313c03bfd6a9a8bc02e930ccbf2b3882a62325e9fb7f5b33b3de222af57e7",
    "scripts/duet_runner.py": "7e17136fb387face1ad1f5f6b0638e2c18be9354dbe676c938d98c7e755009c4",
    "scripts/duet_server.py": "680c8928467ab6990921c3f5b990354fbc1c37b502d86e6e146317346470f286",
    "scripts/duet_ui.py": "f72871e79d02c6b6cd9c697d2d4592001671dc052d0ca2ba8b066960226a62d5",
    "scripts/guard.py": "ff39a457ff1fd738c9aca67214d625b71de3d4862bda1cb6849dd80bf87ce2f5",
    "scripts/history.py": "701df2c1685828190a6a49305d6ede46be1d658f1aa317d58e65afc33ca3b93b",
    "scripts/isolate.py": "35a27c4c5fe0cacd562368651f085b333c950ff90d8a1151f3130a5ef4ed865a",
    "scripts/live.py": "2d8ceaa6e488a1b6821fe6339c9df580611efdf1edbab072daf83a89d0dce299",
    "scripts/peer.py": "17434de4de7819345158ba90b03714d1498e07b40a82bffe2a635b233f85efda",
    "scripts/privacy.py": "0d9abb5ef97dd9b7d17df1c96cc580b3a1f78aedbd9a4debdf62f8817ad377ee",
    "scripts/protect.py": "61afdbc992d7aaf7aa1f9c8ed1318671504415f057f1b7e2172b1ba80562448c",
    "scripts/reconcile.py": "cbae07abafad02d1496b6e777ce600d5b048f50bc46b712acd04bf5ff4306ed2",
    "scripts/relay.py": "f79acda9a5a6cf40ec280b26077b68b666ee61f9ced5c9ff1aa6c119ec910056",
    "scripts/repo_state.py": "436be1abb18e0c70c8b3cbacb43e97a03a720c4635794c141d24bb4334c6982c",
    "scripts/safety.py": "40fcd52c947dcba72f803d840907af85eaf18634f961cc876da30dd3e6c71002",
    "scripts/script_targets.py": "64ef334a79e171eca972884d1e78a56ab6f482330172dab05f8c0426132572b2",
    "scripts/shell_targets.py": "19ae6c6b14dadd3b1bd7507557d62e4e042f4a9e7e5491a334bd2654b20e7b2d",
    "scripts/snapshots.py": "e54afabf0cbc04169d2b753b4a18d4710b2fb47e61991bceae3e1bcec7f57933",
    "scripts/structured.py": "45dc06d99481a3a3bffdb5598258dfa92a053aabb553e5c9d45f343ca97d9f59",
    "scripts/transaction.py": "7c0bf2800deddadf40807523f86eaefa060412c82337a75050fb55f287b9eeb3",
    "scripts/webcheck.py": "9e951b5cb490b84533fd3a530fdf6cd2feef3d24d8787472ac0dd7efa14d08c1",
    "scripts/writer.py": "299dfa8a40692cf3b1f0f1ab09f6e0d4526034a817e8df095031b5e1e648d43d",
    "scripts/writer_service.py": "70c16c0c03f157709579fe933890245a770d42ee794c9bfdd1bbde4484df61ec"
}


# Files changed since the published 7.0.0 package.
V700 = {
    "SKILL.md": "d0cf8b34004cb3be07b4e5de15aed8162c7045abf81d32fc482cc216a0a9c083",
    "scripts/always_setup.py": "7584f259d93498e00871c358276a9dc6c80eb145100c3f0bd788a562ec77fdcb",
    "scripts/duet_mcp.py": "9ee807fbbdf032afacefa4a8b87dbefbfc2f51d07b3f77226a70a3e244d5afd6",
    "scripts/relay.py": "addbafd19e661a4d35e960cd9f658459bf6d1fed46485badf73fdbaa20c89641"
}


# Files changed since the published 7.0.1 package.
V701 = {
    "SKILL.md": "bbee1c874eb78bfe765d11bdf4157c50b0404b909a12eebd47218010e3877900",
    "scripts/always.py": "d62b634e38c87e0980d3bf24a60948fd5d4702e5ef2462845898bf30b8031555",
    "scripts/always_service.py": "e721a93c64c7f93a9c41e95a7edee0bec66a9bae058cf9539350e9a19bfd3213",
    "scripts/always_setup.py": "10192289a0ad9da6b0d7c19d9b3404e1510bc61c61452cdd5090465fafcb25da",
    "scripts/autosave.py": "4ca85b1a1841efe2de360b7ccb1353b62b75127cbb2dde5a08d9bc0cb72f51fb",
    "scripts/coordination.py": "0ea393c66a45ef894c5c8a02dbecf68a0f356952b638ff0234fdbf5b9b434f5c",
    "scripts/duet_mcp.py": "e0942c902b171a8046c652dcd534fc538b03e1b3fd6dbd73b17a5cf93c486a64",
    "scripts/relay.py": "c23eb69588bf86788fa5f8b1c2b00b2bb95504aab56950761ac3b18d13e83b0d",
    "scripts/webcheck.py": "7765de41032682bc5f731a32e9d3d6faa427da115dda08132efc857e44e45e95"
}


# Files changed since the published 7.0.2 package.
V702 = {
    "SKILL.md": "fc34570c8310f5cf31ff9ea0ca6f0e08fd0d7852dc887d6a529639e3c4d16ba6",
    "scripts/duet.py": "8c4acc2acc6bffafa9febcb2a48ff5f2ced187b4bf85ffbba71dda8780032171",
    "scripts/duet_ui.py": "f72871e79d02c6b6cd9c697d2d4592001671dc052d0ca2ba8b066960226a62d5",
    "scripts/always_service.py": "b5b5ea2e627ea7b986bc80c099854629ed06aeb07811384ed228eddc31a9bccf",
    "scripts/always_setup.py": "b987360e907e12f8150f164ac02490e16f0a0fe6857c7236c818274a40ab8fa3",
    "scripts/duet_merge.py": "adbed534bf36953ea5df70a54d074e52d337ad7e4dec758b1d0b0e3ed03b106a",
    "scripts/duet_mcp.py": "de41850fea90de4c19bf327271ccc6714b4bd5bcb81234d52b54346a0730e8d2",
    "scripts/relay.py": "04e95a5d0d6d8810aa52598198cf3b2e219d24efbc989c5846f107e15b3d1e27",
    "scripts/safety.py": "fbf338405c583b3bd1fd114b6c14896a0ab279e6a0ac08b417d066f15db1dcb2",
    "scripts/structured.cjs": "1f8dd03babcb9af5274e9da124a6e6e017ec6d14a4a31a1a01d8872a831dab24"
}


# Published 7.1.0 files replaced by 7.2.0.
V710 = {
    "SKILL.md": "fcbd2620d7976bac97c7d3685823110aed9f74c4b7895607eadc234cd063e2d4",
    "scripts/agent_merge.py": "3f56bc2e6ed19f94020993c8012ae42b2073851d9b56f976aaa03d8d92cfbe05",
    "scripts/always.py": "971b8bdf9a60c8cca396013fda7cf73a783d571b0d34f85059870ba517ae6996",
    "scripts/always_setup.py": "8b96c68b3e5e8ad2dc2c0fe880b564cdff42b8ba91d2cabc9f058e24cbba4d6e",
    "scripts/autosave.py": "22dd98b6ce68d344a95a3d920fdd78094ee93566ea2d88bd2dd93121e712063b",
    "scripts/coordination.py": "66e320bd6fae84e4adfee46c0ea8e08de57bb20cd5f6f5e4fac88133e9e2978c",
    "scripts/duet.py": "ecec631e9c6f0cb3892fc240d905843f448d6e0aff5bc33a2d5dbcb0dfadf77d",
    "scripts/duet_mcp.py": "b744e2f3e7d37ed7244a579a4872d814a22db1148af71863de1627f6221b0252",
    "scripts/duet_merge.py": "36a970b0955e044b3bee28ce2461b528cc9c2e55f9a87aeaed8a30220209c370",
    "scripts/isolate.py": "f047eff1f5f2e820683751a8251ccb726bcf3a66b9372e0708a90ff99888c618",
    "scripts/portable_isolation.py": "b5062e1189501bc37ca68a3733deff476dfb469325141547b96a7fb90279c319",
    "scripts/relay.py": "36f878b6c618e9dcf336f29e8fb6c247f3b4402a882bf8edd26dc735a892d32e",
    "scripts/safety.py": "3e3ef2522467f179563b8bc321c2950acb9272f3508f460f61246d1b76309448",
    "scripts/structured.cjs": "050441044bee4e97ee14d5ceb1ece3f47f22e984393f924dbdb1270ad65e555b"
}


# Published 7.2.0 upgrade sources.
V720 = {
    "SKILL.md": "ca7600bf8ecaeab800ffcf04b94635dd9f1ba0b669ada791975af9d974c15359",
    "scripts/duet.py": "7153e936674385189756bffc6119058995b12936fe8daa4f9b459acd3e788e74",
    "scripts/duet_merge.py": "ab7bb647b2d2d3aeaba44c45da36a3f3c4fb86a9c5207662e55adf41978f7ad8",
    "scripts/duet_ui.py": "4070839b7e0dfa16ea6110eeee55637e1e4b80d6be7dde4a45d83834cb3f6877",
    "scripts/always_service.py": "5bfd94b7511882d8088f4ff6e4193dd0ac226db7b7856c0334362f767ff322ed",
    "scripts/always_setup.py": "bdcf04bb0263b90c67a2d6f140953b2983bb5cb3badf6191a3f08f54e80034dc",
    "scripts/relay.py": "a69e7fe2ccdd2d88754e70d0b57e9bd26f7ea642fc1c02eec331718fea55c9e5",
    "scripts/safety.py": "5a9b9f35ed99f1fba598164bf355a26936f3d93ec494eb7aeab749ee711b298b",
    "scripts/structured.cjs": "912c1576cde370068d8c2c9e506e8efd0aa8ebf4b24290c6d48a16eb36371a87",
    "scripts/duet_mcp.py": "1c99955d9b42c5c2689debf79ec1d7a26cfc5188c48f9ce6c0340b9e9d3f635b",
    "scripts/agent_merge.py": "4c28767972b9daa406dcf8f51bb9fa405abc45c93223faeb50a4a35af5ff69c9",
    "scripts/isolate.py": "80e6871dc01577282bca1a18fdbabceb9af8c262fc55faf5c188fda1c5f0b5b8",
    "scripts/reconcile.py": "66f3980194a0f0168563cc575391fe0de5d1cafcf5ea7cdfb398a44ef615c7b3",
    "scripts/backups.py": "c630b49f8576ff02f10db8b79c81730cf07a9557f40b7e78ab93f43d0fc07ffd",
    "scripts/webcheck.py": "1414dc3c264fb2a06417ea1bbc321852790b6d339e97afdb604a71d96bc1c8cd",
    "scripts/snapshots.py": "e54afabf0cbc04169d2b753b4a18d4710b2fb47e61991bceae3e1bcec7f57933",
    "scripts/coordination.py": "47c7ed9b11e6c6dc81adce7230cfa12d3e35c3e610118effdad2ab075b5e4663"
}


V800 = {
    "SKILL.md": "7337b4d7086fc6e3947d68ba93bffa1bddc26a2e359a305a02aedc890baeb355",
    "scripts/relay.py": "f0a6cf366fd65628749572833951929cf496e827c971d14b4a633050d7757f58",
    "scripts/always_setup.py": "26c3972af1bda7f158f48f739fcd376b62b0d4a65988d23b540ed9f791124b03",
    "scripts/duet_mcp.py": "78a300c281d629b0e8162e87a87b76add3a39522ca3ce27cca8ae5bbe480bfba",
    "scripts/project_merge.py": "3f973c4d28631cfbe388df89f7b3120693bcf515c64a9b8da65ad1975734a72e",
    "scripts/project_policy.py": "8ac4d2550c62be14fb7bc3f19469f9c82075d21b8cbb24db54ee83b35d4c0d76",
    "scripts/project_analysis.py": "31bb56849cd439a7a5fe2d8fea88a3188998a3bddfe31233351322800f92b1de",
    "scripts/project_proposal.py": "236b30f4e6903bac73058956776508e1221321f1c603115461cba743cdddf1a7",
    "scripts/structured.cjs": "0f4d7eab00579a705ab9e8ac234bddb6026ca0620d6bcedf218d97ad2be47684",
    "scripts/webcheck.cjs": "40c476bc2079f7f0c1b44f8bff2b4f146163ba84ebcbbc0258396587f4491131"
}


V810 = {
    "SKILL.md": "a7d18844b1a561f389b54c3674120a57ac207e975a813ec22490b7a1bb8d2c14",
    "scripts/always.py": "827ff4661efddf70ffd6e70898360819af98c96a541575740977642913caeaf6",
    "scripts/always_service.py": "5bfd94b7511882d8088f4ff6e4193dd0ac226db7b7856c0334362f767ff322ed",
    "scripts/always_setup.py": "9e0b7c0b047d4723509d5ac49d34d6c055a2a08a75f6ed6cb246069ec7c69794",
    "scripts/autosave.py": "56e0e4c3f96f908fa36b9f2bd21e772628587a7fee10a8526b736e3c916a65ef",
    "scripts/coordination.py": "47c7ed9b11e6c6dc81adce7230cfa12d3e35c3e610118effdad2ab075b5e4663",
    "scripts/duet_mcp.py": "9befca1955f72f7662b30e756b5033d5cff156da7747857a443be5267e2a8b91",
    "scripts/live.py": "2d8ceaa6e488a1b6821fe6339c9df580611efdf1edbab072daf83a89d0dce299",
    "scripts/privacy.py": "0d9abb5ef97dd9b7d17df1c96cc580b3a1f78aedbd9a4debdf62f8817ad377ee",
    "scripts/relay.py": "0638ab8ab96bf0d59dcb7cd6bdc44ae4e71d194f91742ae8d72f846f681a47e1"
}

V811 = {
    "SKILL.md": "14ed014e50b66027c5a0f2a9d6b4bcdda4d5bf19926533861e2b942437870042",
    "scripts/always.py": "2772ded461a66bf5bd528fd45b7eb39f83ec5f20bb0cd7747849e85e36540577",
    "scripts/always_service.py": "a46dc53c378010ee150dadab3587d6516b632798fb75110b8f76310d9037748f",
    "scripts/always_setup.py": "671d910761a8b479c01d0de5a7751d5afcedb4230432f15b04ef715874bde867",
    "scripts/autosave.py": "f0052d6e1d8411c122ef0161c6f4970074f23db93424102f316526c724f6b33e",
    "scripts/coordination.py": "83d7c79ecbc219b87d7fbe67873673a25979f3c8204ecfda162a351e5fc02a57",
    "scripts/duet_mcp.py": "4c85f22639f5889df06310a0c209921dddfa5e7ff23df70b27165f3dd6b18ce8",
    "scripts/live.py": "cffec947762a47f9876363c6e9037fdfb0ed0d64b07d58d29ad3239eaafb32c5",
    "scripts/privacy.py": "2860a87d97d6ba71ea4726738ba4212c315e5dddf464ce38ceb61609f43d0a6e",
    "scripts/relay.py": "03ee78194acd13136d6710e7497fefb29bef1d2d0f354448d0e540e1247d00f4"
}
V812 = {
    "SKILL.md": "66fded4f0741e58ba45472dc42b5c31364830a9c323dc2ddfb8773d9bc86ef4c",
    "scripts/always_setup.py": "2f8014a5a0dba5c851430ab8757daaf52f855c8485140f33f4fd93ad48c64f82",
    "scripts/duet_mcp.py": "de98fbdfc17194a6277033bc95ca5762e8a9bbf188fb3c0929326e4f912bccd0",
    "scripts/relay.py": "f9e6f398b20d8d91e1e45be743c8a3ed2445aa38b6f4ff4cc6c8cb54199bd4e6"
}

def current(path):
    def linked(p):
        if os.name == "nt" and os.path.lexists(p):
            return bool(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return p.is_symlink()
    if linked(path) or any(linked(p) for p in path.parents if p != p.parent):
        raise ValueError(f"연결된 경로입니다. {path}")
    return path.read_bytes() if path.exists() else None


def hook_command(script, agent):
    if os.name == "nt":
        exe = Path(sys.executable).as_posix()
        target = script.as_posix()
        # Claude's explicit PowerShell shell also works without Git Bash.
        if agent == "claude-code":
            quote = lambda s: "'" + s.replace("'", "''") + "'"
            return f"& {quote(exe)} -I -S -B -X utf8 {quote(target)} {agent}"
        if any(c in exe + target for c in '$`%!"\r\n'):
            raise ValueError("Unsupported shell characters in Codex hook path")
        return f'"{exe}" -I -S -B -X utf8 "{target}" {agent}'
    return shlex.join([sys.executable, "-I", "-S", "-B", str(script), agent])


def register(raw, script, agent, remove):
    config = json.loads(raw)
    if not isinstance(config, dict) or not isinstance(config.get("hooks", {}), dict):
        raise TypeError("Expected JSON object")
    if agent == "claude-code" and config.get("disableAllHooks") is True and not remove:
        raise ValueError("Claude Code disableAllHooks=true. Check settings.json.")
    hooks = config.setdefault("hooks", {})
    command = hook_command(script, agent)
    changed = False
    for event in ("UserPromptSubmit", "Stop", "PostToolUse", "PreToolUse"):
        group = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
        if os.name == "nt" and agent == "claude-code":
            group["hooks"][0]["shell"] = "powershell"
        if event == "PreToolUse":
            group["matcher"] = "^apply_patch$" if agent == "codex" else "^(Edit|Write|MultiEdit|NotebookEdit)$"
        if remove and event not in hooks:
            continue
        rows = hooks.get(event, [])
        if not isinstance(rows, list) or any(
                not isinstance(r, dict) or not isinstance(r.get("hooks"), list)
                or any(not isinstance(h, dict) for h in r["hooks"]) for r in rows):
            raise TypeError("Invalid hook group")
        if event == "Stop":
            # Migrate only the exact group we shipped. Never modify custom
            # commands or silently copy the trust decision for the old hash.
            legacy = group
            group = {"hooks": [dict(legacy["hooks"][0], timeout=20)]}
            if legacy in rows:
                if group in rows:
                    rows.remove(legacy)
                else:
                    rows[rows.index(legacy)] = group
                changed = True
        groups = [group]
        if event == "PreToolUse":
            from onboarding import shell_matcher
            matcher = shell_matcher()
            groups.append(dict(group, matcher=matcher))
        if not remove and any(row not in groups and (str(script) in hook.get("command", "") or command in hook.get("command", ""))
                              for row in rows for hook in row["hooks"]):
            raise ValueError(f"기존 ContextDuet 훅을 확인하세요. {event}")
        for entry in groups:
            if remove and entry in rows:
                rows.remove(entry)
                changed = True
            elif not remove and entry not in rows:
                hooks.setdefault(event, rows).append(entry)
                changed = True
    if not changed:
        return raw
    return (json.dumps(config, ensure_ascii=False, indent=2) + ("\n" if raw.endswith(b"\n") else "")).encode()


def changes(remove):
    for name, config, agent in [(".codex","hooks.json","codex"),(".claude","settings.json","claude-code")]:
        home = Path.home().resolve()/name
        target = home/"skills"/"relay"
        if not remove:
            for rel in ("scripts/project_merge.py", "scripts/project_analysis.py", "scripts/project_structures.py",
                        "scripts/project_policy.py", "scripts/project_proposal.py", "scripts/project_validate.cjs",
                        "scripts/intent_merge.py", "scripts/portable_fs.py", "scripts/portable_service.py", "scripts/portable_isolation.py",
                        "scripts/structured.py", "scripts/structured.cjs", "scripts/webcheck.py", "scripts/webcheck.cjs",
                        "scripts/agent_merge.py", "scripts/reconcile.py", "scripts/compose.py", "scripts/peer.py", "scripts/coordination.py",
                        "scripts/always.py", "scripts/always_service.py", "scripts/always_setup.py",
                        "scripts/always_web.py", "scripts/always_shared.py", "mac/Menu.swift",
                        "web/extension/manifest.json", "web/extension/bridge.js",
                        "web/preview.html", "web/preview.css", "web/preview.js", "scripts/duet_preview.py",
                        "scripts/duet.py", "scripts/duet_ui.py", "scripts/duet_server.py", "scripts/duet_events.py",
                        "scripts/duet_runner.py", "scripts/duet_merge.py", "scripts/privacy.py", "scripts/history.py", "scripts/duet_mcp.py", "scripts/safety.py", "scripts/snapshots.py", "scripts/transaction.py", "scripts/writer_service.py", "scripts/writer.py", "scripts/protect.py", "scripts/auto_isolate.py", "scripts/script_targets.py", "scripts/isolate.py", "scripts/backups.py", "scripts/shell_targets.py", "scripts/guard.py", "scripts/conflicts.py", "scripts/live.py", HOOK, *V1):
                path = target/rel
                existing = current(path)
                source = SOURCE.parent if rel.startswith("web/extension/") else SOURCE
                if rel.endswith(".cjs"):
                    source = SOURCE/"bundle"
                    if not (source/rel).is_file():
                        raise ValueError("웹 검사기가 없습니다. 저장소에서 npm ci 및 npm run build를 실행하세요.")
                new = (source/rel).read_bytes()
                known = (V1.get(rel), V2.get(rel), V3.get(rel), V31.get(rel), V32.get(rel), V33.get(rel), V34.get(rel), V35.get(rel), V36.get(rel), V37.get(rel), V38.get(rel), V39.get(rel), RELAY_40.get(rel), V401.get(rel), V410.get(rel), V420.get(rel), V421.get(rel), V422.get(rel), V430.get(rel), V431.get(rel), V500.get(rel), V510.get(rel), V520.get(rel), V520_PATCH.get(rel), V530.get(rel), V531.get(rel), V532.get(rel), V600.get(rel), V610.get(rel), V700.get(rel), V701.get(rel), V702.get(rel), V710.get(rel), V720.get(rel), V800.get(rel), V810.get(rel), V811.get(rel), V812.get(rel))
                if existing is not None and existing != new and hashlib.sha256(existing).hexdigest() not in known:
                    raise ValueError(f"로컬 수정본을 보존하기 위해 중단합니다. {path}")
                if existing != new:
                    yield path, existing, new
        path = home/config
        old = current(path)
        if old is None and remove:
            continue
        try:
            new = register(b"{}\n" if old is None else old, target/HOOK, agent, remove)
        except (json.JSONDecodeError, TypeError, UnicodeError) as exc:
            raise ValueError(f"Invalid settings · 기존 설정을 보존합니다. {path}") from exc
        if old != new:
            yield path, old, new


def replace(path, before, after):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        tmp = Path(f.name)
        f.write(after)
    try:
        if current(path) != before:
            raise ValueError(f"동시 변경으로 중단합니다. {path}")
        if before is not None:
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(tmp, path)
        else:
            # If another process created this file, preserve it and roll back.
            os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def apply(action, quiet=False):
    pending = list(changes(action=="remove-hooks"))
    done = []
    try:
        for path, before, after in pending:
            if action != "preview":
                replace(path,before,after)
                done.append((path,before,after))
            if not quiet:
                print(action,path)
    except Exception:
        for path, before, after in reversed(done):
            if current(path)==after:
                if before is None:
                    path.unlink()
                else:
                    replace(path,after,before)
        raise


def exec_python(script, *args):
    argv = [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(script), *args]
    if os.name == "nt":
        # os.execv on Windows detaches from the parent and can lose stdio.
        return subprocess.call(argv)
    os.execv(sys.executable, argv)


def start(args):
    import onboarding
    sys.path.insert(0, str(SOURCE/"scripts"))
    import always_setup as setup

    parser = argparse.ArgumentParser(prog="context-duet start", allow_abbrev=False)
    parser.add_argument("--yes", action="store_true", help="Confirm installation and project connection only. Never grant hook trust.")
    parser.add_argument("--no-share", action="store_true", help="Leave Live and autosave settings unchanged.")
    parser.add_argument("--web", choices=("detect", "off", "auto", "vite", "next"), default="detect")
    parser.add_argument("--web-install", action="store_true", help="Allow npm ci --ignore-scripts for preview dependencies.")
    opts = parser.parse_args(args)
    root = setup.relay.repository()
    identity = setup.preflight(root, opts.web, opts.web_install, not opts.no_share)
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    onboarding.consent(root, opts, interactive)
    apply("install", quiet=True)
    home = Path.home().resolve()/".codex"
    try:
        onboarding.review("trust" if interactive else "doctor", lambda: verify_install(home),
                          home/"hooks.json", hook_command(home/"skills"/"relay"/HOOK, "codex"))
        verify_install(home)
    except (OSError, RuntimeError, ValueError, EOFError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        hint = onboarding.MANUAL if isinstance(exc, onboarding.Unsupported) else ""
        raise ValueError(f"{exc} {hint}\n설치 완료 · 새 연결 보류. Review hooks and rerun start with the same options.") from exc
    flags = ["--parallel", "--web", opts.web, "--expected", identity]
    if opts.web_install:
        flags.append("--web-install")
    if opts.no_share:
        flags.append("--no-share")
    sys.stdout.flush()
    return exec_python(home/"skills/relay/scripts/always_setup.py", "setup", *flags)


def verify_install(home):
    if any(changes(False)):
        raise ValueError("Missing or changed installation. Run preview and install first.")
    current(home/"config.toml")


def main():
    sys.path.insert(0, str(SOURCE.parent))
    import onboarding
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "setup", "always", "verify", "duet", "dashboard", "install", "remove-hooks", "preview", "doctor", "trust", "codex", "mcp", "mcp-install", "mcp-remove"))
    parser.add_argument("args", nargs=argparse.REMAINDER, help="Arguments for codex")
    opts = parser.parse_args()
    if opts.action not in ("duet", "dashboard", "codex", "mcp"):
        for key, default in (("CODEX_HOME", ".codex"), ("CLAUDE_CONFIG_DIR", ".claude")):
            override = os.environ.get(key)
            if override and Path(override).expanduser().resolve() != Path.home().resolve()/default:
                raise ValueError(f"Custom {key} is not supported. Expected ~/{default}.")
    if opts.action == "start":
        return start(opts.args)
    if opts.action == "verify":
        return exec_python(SOURCE/"scripts"/"relay.py", "verify", *opts.args)
    if opts.action in ("setup", "always"):
        if opts.action == "setup":
            apply("install")
        script = Path.home().resolve()/".codex/skills/relay/scripts/always_setup.py"
        if not script.exists():
            parser.error("Run setup first.")
        args = ["setup", *opts.args] if opts.action == "setup" else opts.args
        return exec_python(script, *args)
    if opts.action in ("duet", "dashboard"):
        script = SOURCE / "scripts" / "duet.py"
        return exec_python(script, *opts.args)
    if opts.action == "codex":
        return onboarding.launch(opts.args)
    if opts.args:
        parser.error("Only codex and duet accept additional arguments")
    if opts.action == "mcp":
        script = SOURCE/"scripts"/"duet_mcp.py"
        return exec_python(script)
    if opts.action in ("preview", "install", "remove-hooks"):
        apply(opts.action)
    if opts.action == "doctor":
        print("ContextDuet 8.1.3 ·", sys.platform, "· Python", sys.version.split()[0])
        sys.path.insert(0, str(SOURCE/"scripts"))
        import portable_isolation
        ok, reason = portable_isolation.probe(Path.cwd().resolve())
        print("Isolation:", "available" if ok else "unavailable", reason)
        print("File protection and writer service: macOS only")
    if opts.action in ("install", "doctor", "trust", "mcp-install", "mcp-remove"):
        home = Path.home().resolve()/".codex"
        def verify():
            verify_install(home)
        script = home/"skills"/"relay"/"scripts"/"duet_mcp.py"
        errors = (ValueError, RuntimeError, OSError, EOFError, KeyError, TypeError)
        failed = False
        if opts.action in ("install", "doctor", "trust"):
            try:
                onboarding.review(opts.action, verify, home/"hooks.json",
                                  hook_command(home/"skills"/"relay"/HOOK, "codex"))
            except errors as exc:
                failed = True
                print(f"ContextDuet · {exc}", file=sys.stderr)
                if isinstance(exc, onboarding.Unsupported):
                    print(onboarding.MANUAL, file=sys.stderr)
        if opts.action == "install" and not (sys.stdin.isatty() and sys.stdout.isatty()):
            print("Optional desktop handoffs: npx context-duet@8.1.3 mcp-install")
        elif opts.action != "trust":
            try:
                current(home/"config.toml")
                if opts.action != "mcp-remove":
                    verify()
                onboarding.manage_mcp(opts.action, script, verify)
            except errors as exc:
                failed = True
                print(f"ContextDuet MCP · {exc}", file=sys.stderr)
        return int(failed and opts.action != "install")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"ContextDuet · {exc}")
