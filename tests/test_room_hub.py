"""No live bot, credential, user config, registration or installation is changed by these tests."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MARK = "1234567890abcdef"
ID = "123456789012345678"
GUILD = "234567890123456789"


class Hub(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.room = Path(data.name)
        mod = importlib.util.spec_from_file_location("private_hub", ROOT / "tools/room_hub.py")
        h = self.h = importlib.util.module_from_spec(mod)
        with patch.dict(os.environ, AI_ROOM_HOME=str(self.room)), patch.dict(sys.modules), patch.object(sys, "path", sys.path[:]):
            for name in ("ai_room", "room_control", "plugin_life", "plugin_setup"):
                sys.modules.pop(name, None)
            mod.loader.exec_module(h)
        self.assertEqual(self.room, h.ctl.life.ROOM)
        self.assertEqual(self.room / "state", h.core.STATE)
        self.state = h.core.STATE
        self.state.mkdir()
        for target, kw in [(h.ctl, dict(installed=lambda side: ROOT / "plugins" / side)),
                           (h.ctl.life, dict(app_presence=lambda side, home: "installed"))]:
            p = patch.multiple(target, **kw)
            p.start()
            self.addCleanup(p.stop)

    def req(self, op, **kw):
        return dict({"side":"codex","op":op}, **kw)

    def test_no_unconfirmed_writes(self):
        for op in (*self.h.DO,"handover","second","relayDrop","helperApply","removeApply","tidy",
                   "switch","owner","guild","useChannel","check8","check1"):
            with self.assertRaises(self.h.Problem):
                self.h.command(self.req(op,value=ID,mark=MARK))
        with self.assertRaises(self.h.Problem):
            self.h.handle(self.req("private"))

    def test_handlers_exist_in_both_installed_parsers(self):
        # argparse only. Never dispatch any request here.
        script = """import json,sys
sys.path.insert(0,sys.argv[1])
import plugin_setup as setup
ap=setup.parser()
for argv in json.load(sys.stdin):
 args=ap.parse_args(argv)
 assert args.side==sys.argv[2]
"""
        for side in self.h.APP:
            sample = {k:{} for k in (*self.h.SIMPLE,*self.h.DO,"handover","check1","check2","check4","check5","check6","check8")}
            sample.update(guild=dict(value=GUILD), useChannel=dict(value=f"https://discord.com/channels/{GUILD}/{ID}"),
                          helperPlan=dict(value="off"), helperApply=dict(mark=MARK,value=side),tidy=dict(mark=MARK),
                          owner=dict(value=ID), switch=dict(mark=MARK),relayKeep=dict(mark=MARK,value=ID),
                          relayDrop=dict(mark=MARK,value=ID),removePlan=dict(both=True),removeApply=dict(mark=MARK,manager="move"),
                          watchRemoval=dict(mark=MARK,value="123",revoked=True))
            all_args = [self.h.command(dict(side=side,op=k,confirmed=True,withManager=True,**v)) for k,v in sample.items()]
            self.assertTrue(all(cmd[-2:]==["--side",side] for cmd in all_args))
            p=subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",script,str(ROOT/"plugins"/side/"lib"),side],
                             input=json.dumps(all_args),capture_output=True,text=True,encoding="utf8",timeout=45)
            self.assertEqual(0,p.returncode,p.stderr)

    def test_distrust_wrong_target_tokens_and_extra_arguments(self):
        for bad in ("--confirm","x"*23+".bbbbbb."+"y"*33,"https://example.org",ID+" & start"):
            with self.assertRaises(self.h.Problem):
                self.h.command(self.req("useChannel",confirmed=True,value=bad))
        with self.assertRaises(self.h.Problem):
            self.h.display(dict(facts=dict(side="claude")),self.req("progress"))
        with self.assertRaises(self.h.Problem):
            self.h.command(self.req("arbitrary",confirmed=True))
        out = self.h.display(dict(facts=dict(choices=[dict(id="unsafe",label="x",args=["--confirm"])])),self.req("helper"))
        self.assertEqual([],out["actions"])

    def test_pending_actions_keep_exact_identifiers(self):
        for key in ("notice-fresh","roster-fresh","channel-fresh"):
            answer=dict(state="stuck",facts={},action=dict(id=key,label="retry",args=["do","channel","--give-up",MARK]))
            button=self.h.display(answer,self.req("channel"))["actions"][0]
            self.assertEqual(["do","channel","--give-up",MARK,"--side","claude"],
                             self.h.command(dict(button,side="claude",confirmed=True)))
        job=self.req("watchRemoval",mark=MARK,value="4357",revoked=True)
        for _ in range(3):
            button=self.h.display(dict(state="waiting",facts={}),job)["actions"][0]
            self.assertEqual(self.h.command(job),self.h.command(dict(button,side="codex")))
        self.assertEqual([],self.h.display(dict(state="done",facts={}),job)["actions"])

    def test_scope_and_mark_bind_each_preview(self):
        h=self.h
        for both in (True,False):
            args=["removal","--side","codex"]+(["--both"] if both else [])+["--relay","keep","--confirm","--mark",MARK]
            res=dict(state="todo",facts=dict(both=both),action=dict(id="remove-confirm",args=args,label="test"))
            req=self.req("removePlan",both=both)
            self.assertNotIn("--confirm",h.command(req))
            button=h.display(res,req)["actions"][0]
            with self.assertRaises(h.Problem):
                h.display(res,self.req("removePlan",both=not both))
            self.assertEqual(button["both"],both)
            self.assertEqual(button["mark"],MARK)
            self.assertIn("--confirm",h.command(dict(button,confirmed=True,side="codex")))
            with self.assertRaises(h.Problem):
                h.command(dict(button,confirmed=True,side="codex",mark=""))

    def test_removal_choices_preserve_side_and_relay(self):
        h=self.h
        f=dict(side="codex",choices=[dict(id="remove-helper-move",args=["removal","--manager","move"],label="move")])
        btn=h.display(dict(facts=f),self.req("removePlan",relay="keep"))["actions"][0]
        self.assertEqual(["removal","--relay","keep","--manager","move","--side","codex"],h.command(dict(btn,side="codex")))

    def test_no_unrelated_wake_or_reusing_a_preview(self):
        h=self.h
        self.assertEqual("original",h.handle(self.req("startPlan"))["actions"][0]["op"])
        setup=self.state/"setup-codex.json"
        example=dict(label="example",session="original",side="codex")
        setup.write_text(json.dumps(example))
        reg=self.room/"registry.json"
        reg.write_text(json.dumps(dict(sessions=[example])))
        first=h.handle(self.req("startPlan"))
        for test in first["actions"]:
            with patch.object(h,"call",return_value=dict(state="done",facts={},say="ok")) as call:
                h.handle(dict(test,side="codex",confirmed=True))
                self.assertEqual(1,call.call_count)
        setup.write_text(json.dumps(dict(example,label="other")))
        with patch.object(h,"call") as call, self.assertRaises(h.Problem):
            h.handle(dict(first["actions"][0],side="codex",confirmed=True))
        call.assert_not_called()

    def test_preview_legacy_rechecked_before_writing(self):
        h=self.h
        seen=dict(items=[dict(id="skill",what="old",where="path 1")],set_up=True)
        with patch.object(h,"call",return_value=seen):
            btn=h.handle(self.req("legacy"))["actions"][0]
        seen["items"][0]["where"]="path 2"
        with patch.object(h,"call",return_value=seen) as call, self.assertRaises(h.Problem):
            h.handle(dict(btn,side="codex",confirmed=True))
        self.assertEqual(1,call.call_count)
        self.assertNotIn("--remove",call.call_args.args[1])

    def test_not_running_different_code_or_disabled_plugin(self):
        h=self.h
        with patch.object(h,"call") as call:
            with patch.object(h.ctl,"same_package",return_value=False), self.assertRaises(h.Problem):
                h.handle(self.req("progress"))
            with patch.object(h.ctl.life,"app_presence",return_value="disabled"), self.assertRaises(h.Problem):
                h.handle(self.req("progress"))
        call.assert_not_called()

    def test_empty_install_and_stale_cache_are_not_version_errors(self):
        h = self.h
        for side in ("codex", "claude"):
            for presence, root in [("absent", None), ("absent", ROOT / "plugins" / side), ("unknown", None)]:
                with self.subTest(side=side, presence=presence, root=root), \
                        patch.object(h.ctl, "installed", return_value=root), \
                        patch.object(h.ctl, "home", return_value=self.room / side), \
                        patch.object(h.ctl.life, "app_presence", return_value=presence), patch.object(h, "call") as execute:
                    for op in ("progress", "compare"):
                        out = h.handle(self.req(op, side=side))
                        self.assertEqual(out["state"], "todo")
                        self.assertIn("安裝或更新", out["message"])
                        self.assertIn(h.APP[side], out["message"])
                        self.assertNotIn("版本", out["message"])
                        self.assertFalse(out.get("can_activate"))
                    with self.assertRaises(h.Problem):
                        h.handle(self.req("begin", side=side, confirmed=True))
                    execute.assert_not_called()

    def test_compare_distinguishes_disabled_mismatch_and_unfinished(self):
        h = self.h
        for state, match, text in [("disabled", True, "已停用"), ("installed", False, "內容與安裝包不同"),
                                   ("unknown", True, "未能確認"), ("installed", True, "一致")]:
            with self.subTest(state=state, match=match), patch.object(h.ctl.life, "app_presence", return_value=state), \
                    patch.object(h.ctl, "same_package", return_value=match):
                out = h.handle(self.req("compare"))
                self.assertIn(text, out["message"])
                self.assertFalse(out["can_activate"])

    def test_first_step_shows_next_action_and_preserves_blocked_message(self):
        h = self.h
        data = dict(state="todo", facts=dict(side="codex", finished=False, step=1, flow="first"),
                    say="DC 平台還沒設定好：做到第 1 步。")
        out = h.display(data, self.req("progress"))
        self.assertIn("檢查環境", out["message"])
        self.assertIn("開始設定", out["message"])
        data.update(say="請先處理原有設定")
        self.assertEqual(h.display(data, self.req("progress"))["message"],data["say"])
        data.update(state="blocked")
        self.assertEqual(h.display(data, self.req("progress"))["message"],data["say"])

    def test_manual_portal_step_is_visible_after_guild_and_on_resume(self):
        for op, state, step in [("guild","done",2), ("check2","done",2), ("progress","todo",4)]:
            f = dict(side="claude", finished=False, flow="first", step=step)
            out = self.h.display(dict(say="下一步", state=state, facts=f), self.req(op,side="claude"))
            self.assertIn("第 3 步", str(out["rows"]))
        out = self.h.display(dict(say="請先處理",state="stuck",facts=f), self.req("progress",side="claude"))
        self.assertNotIn("第 3 步", str(out["rows"]))

    def test_token_window_distinguishes_pending_from_saved_and_keeps_errors(self):
        for op, side in (("check4","codex"), ("token","claude")):
            req = self.req(op, side=side)
            facts = dict(side=side, window_open=True, token_saved=False)
            data = dict(say="原有提示", facts=facts, state="waiting")
            self.assertIn("尚未存入", self.h.display(data,req)["message"])
            with patch.object(self.h.ctl.wizard, "load_result", return_value={"pairing":True}):
                msg = self.h.display(data,req)["message"]
                self.assertIn("背景配對",msg)
                self.assertNotIn("按「確定」",msg)
            facts.update(token_saved=True)
            msg = self.h.display(data,req)["message"]
            self.assertIn(self.h.APP[side],msg)
            self.assertIn("核對金鑰",msg)
            facts.update(problems=["timeout"])
            self.assertEqual(self.h.display(data,req)["message"],data["say"])
            facts.update(problems=[],window_open=False)
            self.assertEqual(self.h.display(data,req)["message"],data["say"])
            facts.update(window_open=True,window_python="python.exe")
            self.assertEqual(self.h.display(data,req)["message"],data["say"])
            data.update(state="stuck",say="已逾時，按「打開金鑰視窗」。")
            self.assertEqual(self.h.display(data,req)["message"],"已逾時，按「開啟金鑰專用視窗」。")

    def test_private_python_only_after_successful_digest(self):
        h=self.h
        tag="3.14.10-abcdef123456"
        dest=self.room/"python"/tag
        dest.mkdir(parents=True)
        lib=self.room/"lib"
        lib.mkdir()
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,"w") as z: z.writestr("python.exe",b"sample")
        payload=stream.getvalue()
        address="https://www.python.org/ftp/python/test.zip"
        pin=dict(url=address,sha256="f"*64,max_bytes=10000)
        def save(): (lib/"python_pin.json").write_text(json.dumps(pin))
        save()
        def get(*args,**kwargs):
            buf=io.BytesIO(payload)
            buf.geturl=lambda:address
            return buf
        attempt=dict(facts=dict(attempt=dict(tag=tag,folder=str(dest),id="dummy")))
        with patch("urllib.request.urlopen",side_effect=get),patch.object(h,"call",return_value=attempt) as call:
            with self.assertRaises(h.Problem):
                h.private_python(self.room,"claude")
            self.assertIn("--failed",call.call_args.args[1])
            self.assertFalse((dest/"python.exe").exists())
            (dest/"python.zip.part").unlink()
            pin["sha256"]=hashlib.sha256(payload).hexdigest()
            save()
            h.private_python(self.room,"claude")
            self.assertEqual(call.call_args.kwargs["python"],dest/"python.exe")
            self.assertEqual("private-python",call.call_args.args[1][0])


if __name__=="__main__":
    unittest.main()
