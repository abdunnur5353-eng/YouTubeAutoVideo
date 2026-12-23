import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.keys import ApiError
from core import studio


def visual(subject):
    return {
        "subject": subject,
        "characterAppearance": "A middle-aged detective with sharp eyes, silver hair, and a distinctive narrow face",
        "clothing": "A charcoal wool coat, burgundy scarf, leather gloves, and period-appropriate polished boots",
        "facialExpression": "Focused, alert expression with restrained suspicion and a subtle furrowed brow",
        "environment": "A rain-soaked museum gallery with marble floors, locked display cases, and distant city lights",
        "cameraAngle": "Low three-quarter over-the-shoulder angle with a cinematic 35 millimeter lens",
        "composition": "Layered foreground evidence, central character, and deep background perspective with clear negative space",
        "lighting": "Warm desk-lamp key light against cool moonlit shadows and a faint red practical accent",
        "colorPalette": "Deep navy, muted crimson, tarnished brass, charcoal gray, and restrained amber highlights",
        "artDirection": "Premium illustrated film-noir production design with tactile textures and realistic spatial continuity",
    }


def question_data():
    return {
        "scenario": "A rare watch vanished from the locked museum gallery during a rainstorm.",
        "clues": ["The gallery clock stopped at 8:10.", "The east window was sealed from inside."],
        "question": "Which curator had the only possible route to the display?",
        "options": ["Mara, the night curator", "Oren, the visitor", "Lena, the guard", "Pavel, the cleaner"],
        "correctIndex": 0,
        "explanation": "Mara's statement places her outside after the sealed window proves nobody used that route.",
        "questionVoiceover": "A watch vanished in a locked museum. The window was sealed, and the gallery clock stopped. Who had the only route? A, Mara. B, Oren. C, Lena. D, Pavel.",
        "answerVoiceover": "The answer is Mara. The sealed window rules out the route she claimed, while the clock fixes the time.",
        "questionVoice": {"emotion": "curious", "style": "clear mystery narrator", "speakingSpeed": "1.0x", "pauses": ["after the options"], "emphasis": ["sealed window"]},
        "answerVoice": {"emotion": "confident", "style": "dramatic reveal narrator", "speakingSpeed": "0.95x", "pauses": ["before the name"], "emphasis": ["Mara"]},
        "visual": visual("The locked watch display and four suspects seen in silhouette"),
        "revealVisual": visual("The detective points to the sealed window as the culprit is exposed"),
    }


class StudioTests(unittest.TestCase):
    def test_story_request_allows_exactly_120_frames_but_rejects_more(self):
        config = studio._request_config({
            "track": "story", "topic": "Haunted lighthouse", "language": "en-US",
            "durationMinutes": 10, "frameSeconds": 5,
        })
        self.assertEqual(config["frameCount"], 120)
        with self.assertRaisesRegex(ValueError, "120"):
            studio._request_config({
                "track": "story", "topic": "Haunted lighthouse", "language": "en-US",
                "durationMinutes": 11, "frameSeconds": 5,
            })

    def test_quiz_requires_four_distinct_options_and_two_detective_clues(self):
        item = question_data()
        item["options"][3] = item["options"][0]
        with self.assertRaisesRegex(ValueError, "takrorlangan"):
            studio._normalize_question(item, 1, "16:9", "detective")
        item = question_data()
        item["clues"] = ["Only one clue"]
        with self.assertRaisesRegex(ValueError, "2 ta"):
            studio._normalize_question(item, 1, "16:9", "detective")

    def test_quiz_timeline_has_non_overlapping_timer_and_reveal_scenes(self):
        question = studio._normalize_question(question_data(), 1, "16:9", "detective")
        extras = {
            "openingHook": "Can you solve a locked-room mystery before the evidence disappears?",
            "outroCTA": "Share your score and challenge a friend to solve the next case.",
            "openingVisual": visual("A rain-darkened detective room with a lit case board"),
            "outroVisual": visual("The detective closes the final case file beneath a warm desk lamp"),
        }
        state = {
            "settings": {
                "track": "detective", "language": "en-US", "aspectRatio": "16:9",
                "timerSec": 15, "visualStyle": "cinematic", "transition": "cross_dissolve",
            }
        }
        scenes = studio._compile_quiz(state, [question], extras)
        self.assertEqual(len(scenes), 4)
        self.assertEqual(scenes[1]["timerSec"], 15)
        self.assertEqual(scenes[1]["endSec"] - scenes[1]["startSec"], scenes[1]["durationSec"])
        self.assertEqual(scenes[2]["kind"], "reveal")
        for earlier, later in zip(scenes, scenes[1:]):
            self.assertEqual(earlier["endSec"], later["startSec"])
            self.assertTrue(earlier["imagePrompt"])
            self.assertTrue(earlier["ttsPrompt"])

    def test_gemini_daily_limit_is_saved_and_shared_across_instances(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "limits.json"
            limiter = studio.GeminiRateLimiter(path, rpm=10, tpm=1000, rpd=1)
            key = {"key": "secret-test-key"}
            cancel = threading.Event()
            limiter.acquire(key, 100, cancel)
            restarted = studio.GeminiRateLimiter(path, rpm=10, tpm=1000, rpd=1)
            with self.assertRaises(ApiError) as caught:
                restarted.acquire(key, 100, cancel)
            self.assertEqual(caught.exception.kind, "daily")

    def test_project_persists_only_request_and_production_state(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(studio, "ROOT", Path(folder)):
                project = studio.create_project({
                    "track": "funny", "topic": "Animal oddities", "language": "uz",
                    "questionCount": 15, "timerSec": 12,
                })
                loaded = studio.get_project(project["id"])
            self.assertEqual(loaded["status"], "queued")
            self.assertEqual(loaded["settings"]["questionCount"], 15)
            self.assertNotIn("apiKey", loaded)

    def test_quiz_generation_saves_a_complete_validated_package_without_network(self):
        raw_question = question_data()
        raw_question.update({
            "questionOverlay": "Who had the only route?",
            "answerOverlay": "Mara. The sealed window rules out the other route.",
            "questionVoice": {"emotion": "curious", "style": "clear narrator", "speakingSpeed": "1.0x", "pauses": ["after clues"], "emphasis": ["locked room"]},
            "answerVoice": {"emotion": "confident", "style": "dramatic reveal", "speakingSpeed": "0.9x", "pauses": ["before answer"], "emphasis": ["Mara"]},
            "cameraMovement": "slow push toward the sealed window",
            "transition": "cut",
        })
        response = {
            "openingHook": "One locked room, four suspects, and a single clue that changes everything.",
            "outroCTA": "Share your score and challenge a friend to solve the next case.",
            "openingVisual": visual("A dramatic locked-room evidence board"),
            "outroVisual": visual("A detective closing the solved case file"),
            "questions": [raw_question],
        }

        class FakeKeyManager:
            def __init__(self, *_args, **_kwargs):
                pass

            def complete(self, system, _user, **_kwargs):
                if system.startswith("Independently audit"):
                    return json.dumps({"reviews": [{"valid": True, "reason": "The clues prove one answer."}]})
                return json.dumps(response)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as folder, patch.object(studio, "ROOT", Path(folder)), \
                patch.object(studio, "StudioKeyManager", FakeKeyManager):
            project = studio.create_project({
                "track": "detective", "topic": "The missing museum watch", "language": "en-US",
                "questionCount": 1, "timerSec": 10,
            })
            studio.generate_project(project["id"], object())
            loaded = studio.get_project(project["id"])
        self.assertEqual(loaded["status"], "completed")
        self.assertEqual(len(loaded["questions"]), 1)
        self.assertEqual(len(loaded["scenes"]), 4)
        self.assertEqual(loaded["qualityChecks"][0]["status"], "passed")
        self.assertEqual(loaded["scenes"][1]["question"]["correctAnswer"], "Mara, the night curator")

    def test_story_generation_keeps_scene_timing_and_visual_continuity(self):
        response = {
            "continuityBible": "Mara is silver-haired, wears a navy coat and carries the same brass lantern.",
            "scenes": [{
                "voiceover": "Mara found fresh footprints beside the lighthouse door.",
                "overlayText": "Footprints in the salt",
                "visual": visual("Mara finding wet footprints beside the lighthouse entrance"),
                "voice": {"emotion": "uneasy", "style": "restrained cinematic narration", "speakingSpeed": "0.95x", "pauses": ["after the footsteps"], "emphasis": ["lighthouse door"]},
                "cameraMovement": "slow tracking shot toward the footprints",
                "transition": "fade",
                "soundDesign": "A distant buoy bell rings once as the lantern flickers",
            }],
        }

        class FakeKeyManager:
            def __init__(self, *_args, **_kwargs):
                pass

            def complete(self, *_args, **_kwargs):
                return json.dumps(response)

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as folder, patch.object(studio, "ROOT", Path(folder)), \
                patch.object(studio, "StudioKeyManager", FakeKeyManager):
            project = studio.create_project({
                "track": "story", "topic": "The lighthouse keeper", "language": "en-US",
                "durationMinutes": 1, "frameSeconds": 60, "visualStyle": "horror",
            })
            studio.generate_project(project["id"], object())
            loaded = studio.get_project(project["id"])
        scene = loaded["scenes"][0]
        self.assertEqual(loaded["status"], "completed")
        self.assertEqual(scene["durationSec"], 60)
        self.assertIn("Mara is silver-haired", scene["imagePrompt"])
        self.assertEqual(scene["soundEffects"][-1]["name"], "story_cue")

    def test_story_generation_resumes_after_a_saved_block(self):
        class FakeKeyManager:
            total_calls = 0

            def __init__(self, *_args, **_kwargs):
                pass

            def complete(self, _system, user, **_kwargs):
                FakeKeyManager.total_calls += 1
                if FakeKeyManager.total_calls == 2:
                    raise RuntimeError("HTTP 503: model temporarily unavailable")
                first, last = map(int, re.search(r"Write story scenes (\d+) through (\d+)", user).groups())
                result = {
                    "continuityBible": "Mara always wears a navy coat and carries a brass lantern.",
                    "scenes": [{
                        "voiceover": f"Mara follows clue {index} through the silent harbor.",
                        "overlayText": f"Harbor clue {index}",
                        "visual": visual(f"Mara follows harbor clue number {index}"),
                        "voice": {"emotion": "curious", "style": "quiet documentary narrator", "speakingSpeed": "1.0x", "pauses": ["at the comma"], "emphasis": ["harbor"]},
                        "cameraMovement": "steady tracking shot",
                        "transition": "fade",
                        "soundDesign": "Soft harbor bell in the distance",
                    } for index in range(first, last + 1)],
                }
                return json.dumps(result)

            def close(self):
                pass

        FakeKeyManager.total_calls = 0
        with tempfile.TemporaryDirectory() as folder, patch.object(studio, "ROOT", Path(folder)), \
                patch.object(studio, "StudioKeyManager", FakeKeyManager):
            project = studio.create_project({
                "track": "story", "topic": "The missing harbor lantern", "language": "en-US",
                "durationMinutes": 1, "frameSeconds": 5,
            })
            studio.generate_project(project["id"], object())
            partial = studio.get_project(project["id"])
            self.assertEqual(partial["status"], "partial")
            self.assertEqual(len(partial["scenes"]), 10)
            studio.queue_project(project["id"])
            studio.generate_project(project["id"], object())
            completed = studio.get_project(project["id"])
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(len(completed["scenes"]), 12)
        self.assertEqual([scene["index"] for scene in completed["scenes"]], list(range(1, 13)))
        self.assertIn("vaqtincha band", partial["error"])

    def test_uploaded_media_and_timeline_manifest_are_export_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            with patch.object(studio, "PROJECTS_DIR", base), patch.object(studio, "ROOT", base / "_studio"):
                project = studio.create_project({
                    "track": "funny", "topic": "Odd animal facts", "language": "uz",
                    "questionCount": 1,
                })
                state = studio.get_project(project["id"])
                state["scenes"] = [studio._scene(
                    1, 0, 5, "Savol ovozi.", "Detailed cinematic animal quiz scene prompt.",
                    "Birinchi savol", "question", "uz", "16:9", timer=5,
                )]
                studio._update_project(state)
                uploaded = studio.save_uploaded_media(project["id"], 1, "evidence.png", b"image bytes")
                body, _, _ = studio.export_content(uploaded, "timeline")
            manifest = json.loads(body)
            scene = manifest["scenes"][0]
            self.assertEqual(scene["mediaStatus"], "uploaded")
            self.assertEqual(scene["voiceStatus"], "script_ready")
            self.assertIsNone(scene["audioAsset"])
            self.assertTrue(scene["ttsPrompt"])
            self.assertEqual(scene["visualAsset"], f"/projects/_studio/{project['id']}/media/scene-0001.png")

    def test_interrupted_project_is_recoverable_after_restart(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(studio, "ROOT", Path(folder)):
            project = studio.create_project({
                "track": "funny", "topic": "Odd animal facts", "language": "uz",
                "questionCount": 1,
            })
            state = studio.get_project(project["id"])
            state["status"] = "generating"
            state["workerToken"] = "previous-process-token"
            state["scenes"] = [studio._scene(
                1, 0, 5, "Savol ovozi.", "Detailed cinematic animal quiz scene prompt.",
                "Birinchi savol", "question", "uz", "16:9", timer=5,
            )]
            studio._update_project(state)
            listed = studio.list_projects()[0]
            recovered = studio.get_project(project["id"])
            queued = studio.queue_project(project["id"])
        self.assertEqual(listed["status"], "partial")
        self.assertEqual(recovered["status"], "partial")
        self.assertIn("yopilgan", recovered["error"])
        self.assertEqual(queued["status"], "queued")


if __name__ == "__main__":
    unittest.main()
