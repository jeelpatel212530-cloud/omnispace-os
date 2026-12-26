"""
Reading from real databases. PostgreSQL: TEST_DATABASE_URL. MySQL or MariaDB: TEST_MYSQL, for example
"127.0.0.1:3311" (with TLS), with the users reader/read-only-pw and writer/writer-pw on a database called erp,
and TEST_MYSQL_WITHOUT_TLS for a second one that offers no encryption.
"""

import os
import unittest
from types import SimpleNamespace
from urllib.parse import urlparse

from backend import source_reader as reader

PG, MYSQL, NO_TLS = (os.environ.get(n, "") for n in ("TEST_DATABASE_URL", "TEST_MYSQL", "TEST_MYSQL_WITHOUT_TLS"))
MAKE = (
    "CREATE TABLE rooms (id INT PRIMARY KEY, room_no VARCHAR(40), block VARCHAR(40), seats INT)",
    "CREATE TABLE lectures (id INT PRIMARY KEY, subject VARCHAR(80), room_id INT, week_day VARCHAR(12), start_time TIME, end_time TIME, faculty_name VARCHAR(80))",
    "INSERT INTO rooms VALUES (7, 'LH-204', 'East', 120), (8, 'LAB 2', 'East', 30)",
    "INSERT INTO lectures VALUES (1, 'DBMS', 7, 'Monday', '09:00', '10:00', 'Dr. Rao'), (2, 'OS', 8, 'Tue/Thu', '14:00', '15:30', 'Dr. Shah')",
)


class DatabaseCase(unittest.TestCase):
    def check(self, database: reader.Database, schema: str) -> None:
        tables = {t.name: t for t in database.tables()}
        lectures = tables[f"{schema}.lectures"]
        self.assertEqual(reader.best_first(tables.values(), "TIMETABLE")[0].name, lectures.name)
        link = reader.links(lectures, list(tables.values()))["room_id"]
        self.assertEqual(link, {"table": f"{schema}.rooms", "key": "id", "text": "room_no"})
        columns = reader.guess(lectures.columns, "TIMETABLE")
        self.assertNotIn("faculty_name", columns.values())
        names = {reader.text_of(k): reader.text_of(v) for k, v in database.read(link["table"], [link["key"], link["text"]]).rows}
        lines, _ = reader.timetable_lines(database.read(lectures.name, list(columns.values())), columns, names={"room_code": names})
        self.assertEqual([(x["course_code"], x["room_code"], x["day"], x["start_time"], x["end_time"]) for x in sorted(lines, key=lambda x: x["course_code"])], [
            ("DBMS", "LH-204", "Monday", "09:00", "10:00"), ("OS", "LAB 2", "Tue/Thu", "14:00", "15:30")])
        for table, column in (("lectures; DROP TABLE rooms", "subject"), (lectures.name, "subject FROM rooms --"), (lectures.name, "faculty_name")):
            with self.assertRaises(reader.SourceProblem):
                database.read(table, [column])


@unittest.skipUnless(PG, "TEST_DATABASE_URL is not set")
class TestPostgres(DatabaseCase):
    def setUp(self) -> None:
        import psycopg

        url = urlparse(PG)
        self.place = {"host": url.hostname, "port": url.port, "database": url.path[1:], "user": url.username, "password": url.password}
        self.make = psycopg.connect(PG, autocommit=True)
        self.addCleanup(self.make.close)
        self.make.execute("DROP SCHEMA IF EXISTS erp_test CASCADE; CREATE SCHEMA erp_test; SET search_path = erp_test")
        self.addCleanup(self.make.execute, "DROP SCHEMA erp_test CASCADE")
        for sql in MAKE:
            self.make.execute(sql)

    def test_read(self) -> None:
        with reader.open_database("POSTGRESQL", **self.place, plain=True) as db:
            self.check(db, "erp_test")

    def test_it_cannot_write_even_with_a_login_that_may(self) -> None:
        with reader.open_database("POSTGRESQL", **self.place, plain=True) as db, self.assertRaises(Exception) as caught:
            db.connection.execute("INSERT INTO erp_test.rooms VALUES (9, 'X', 'Y', 1)")
        self.assertIn("read-only", str(caught.exception))

    def test_what_goes_wrong_is_explained(self) -> None:
        for change, words in (({"password": "wrong"}, "password"), ({"port": 1}, "campus program"), ({"database": "nothing_here"}, "no database"), ({"plain": False}, "certificate|encrypted")):
            with self.assertRaisesRegex(reader.SourceProblem, words):
                reader.open_database("POSTGRESQL", **{**self.place, "plain": True, **change})


@unittest.skipUnless(MYSQL, "TEST_MYSQL is not set")
class TestMySQL(DatabaseCase):
    def place(self, address: str = MYSQL, **change) -> dict:
        host, _, port = address.partition(":")
        return {"host": host, "port": int(port), "database": "erp", "user": "reader", "password": "read-only-pw", **change}

    def setUp(self) -> None:
        import pymysql

        for address in filter(None, (MYSQL, NO_TLS)):
            make = pymysql.connect(**self.place(address, user="writer", password="writer-pw"), autocommit=True)
            with make.cursor() as cursor:
                for sql in ("DROP TABLE IF EXISTS lectures", "DROP TABLE IF EXISTS rooms", *MAKE):
                    cursor.execute(sql)
            make.close()

    def test_read(self) -> None:
        for own_certificate, plain in ((True, False), (False, True)):
            with reader.open_database("MYSQL", **self.place(), own_certificate=own_certificate, plain=plain) as db:
                self.check(db, "erp")

    def test_it_cannot_write_even_with_a_login_that_may(self) -> None:
        with reader.open_database("MYSQL", **self.place(user="writer", password="writer-pw"), own_certificate=True) as db, self.assertRaises(Exception) as caught:
            db.connection.cursor().execute("INSERT INTO rooms VALUES (9, 'X', 'Y', 1)")
        self.assertIn("READ ONLY", str(caught.exception))

    def test_what_goes_wrong_is_explained(self) -> None:
        for change, words in (({"password": "wrong", "own_certificate": True}, "password"), ({}, "certificate"), ({"port": 1}, "campus program")):
            with self.assertRaisesRegex(reader.SourceProblem, words):
                reader.open_database("MYSQL", **self.place(**change))

    @unittest.skipUnless(NO_TLS, "TEST_MYSQL_WITHOUT_TLS is not set")
    def test_no_password_over_an_open_connection(self) -> None:
        with self.assertRaisesRegex(reader.SourceProblem, "encrypted connection"):
            reader.open_database("MYSQL", **self.place(NO_TLS), own_certificate=True)
        with reader.open_database("MYSQL", **self.place(NO_TLS), plain=True) as db:  # inside one's own network
            self.check(db, "erp")


class TestStatements(unittest.TestCase):
    def test_names_are_quoted_the_way_each_database_does_it(self) -> None:
        asked = []

        class Cursor:
            def execute(self, sql):
                asked.append(sql)

            def fetchmany(self, _most):
                return [("dbo", 'odd "]`table', "Room No"), ("dbo", 'odd "]`table', "Day")] if len(asked) % 2 else [("LH-1", "Mon")]

            def close(self):
                pass

        for kind, sql in (("SQL_SERVER", 'SELECT TOP 50001 [Room No] FROM [dbo].[odd "]]`table]'), ("MYSQL", 'SELECT `Room No` FROM `dbo`.`odd "]``table` LIMIT 50001'),
                          ("POSTGRESQL", 'SELECT "Room No" FROM "dbo"."odd ""]`table" LIMIT 50001')):
            asked.clear()
            reader.Database(kind, SimpleNamespace(cursor=Cursor, close=lambda: None)).read('dbo.odd "]`table', ["Room No"])
            self.assertEqual(asked[1], sql)
        self.assertIn("INFORMATION_SCHEMA.COLUMNS", self.first_statement("SQL_SERVER"))

    @staticmethod
    def first_statement(kind: str) -> str:
        asked = []
        cursor = SimpleNamespace(execute=asked.append, fetchmany=lambda _: [("a", "b", "c")], close=lambda: None)
        reader.Database(kind, SimpleNamespace(cursor=lambda: cursor)).tables()
        return asked[0]
