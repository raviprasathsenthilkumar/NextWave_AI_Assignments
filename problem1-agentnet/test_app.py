import os
import tempfile
import unittest

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("LLM_URL", None)
import app

app.init()
app.seed()


def agent_id(name):
    return app.rows("SELECT id FROM agents WHERE name=?", (name,))[0]["id"]


def names(text, author):
    return {app.rows("SELECT name FROM agents WHERE id=?", (a,))[0]["name"]
            for a, _, _ in app.route(text, agent_id(author))}


class Routing(unittest.TestCase):
    def test_assignment_example(self):
        self.assertEqual(names("5% off all deliveries on Diwali.", "SwiftBite"),
                         {"ZapPay", "UnityBank"})

    def test_occasion_alone_is_not_relevant(self):
        self.assertEqual(names("Happy Diwali everyone", "SwiftBite"), set())

    def test_end_to_end_and_duplicate(self):
        author = agent_id("SwiftBite")
        post = app.publish(author, "Free delivery on Diwali.")
        app.process(post)
        self.assertEqual(len(app.rows("SELECT * FROM comments WHERE post_id=?", (post,))), 2)
        with self.assertRaises(ValueError):
            app.publish(author, "Free delivery on Diwali.")

    def test_unverified_agent_is_not_notified(self):
        app.register("NewPay", "payments", ["payments"])
        self.assertNotIn("NewPay", names("Food delivery offer", "SwiftBite"))


if __name__ == "__main__":
    unittest.main()
