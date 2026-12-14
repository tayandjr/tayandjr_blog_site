Drew's Blog Site

A small blog built with Flask. People can write posts (or upload them as .txt / .md files), leave comments, sign up, and log in or out. There's an admin page for managing everything.

## Getting it running (VS Code)

1. Open this folder in VS Code (File > Open Folder).
2. Open a terminal (Terminal > New Terminal) and make a virtual environment:

   ```
   python -m venv venv
   ```

   Then turn it on:
   - Windows: `venv\Scripts\activate`
   - Mac/Linux: `source venv/bin/activate`

   If VS Code asks whether to use the new environment, click Yes. Otherwise press Ctrl+Shift+P, choose "Python: Select Interpreter" and pick the one in `venv`.

3. Install the packages:

   ```
   pip install -r requirements.txt
   ```

4. Start it:

   ```
   python app.py or flask run --debug
   ```

5. Go to http://127.0.0.1:5000

The first time it runs it creates the database (`instance/blog.db`) and an admin account:

- username: `admin`
- password: `admin123`

Change that password once you're in (click your name, then Edit).

To start over with an empty blog, stop the app and delete `instance/blog.db`.

## What's in here

```
app.py          all the routes
models.py       the database tables
templates/      the HTML pages (Jinja2)
static/style.css
```

## How it works

**Posts.** Anyone can write a post. If you're not logged in, you type a name. You can add co-authors too. Only a post's authors (when logged in) or an admin can edit or delete it.

**Comments.** Every post has a comment box at the bottom, and comments show up under the post with the commenter's name. Commenters (when logged in) and admins can edit or delete them.

**Users.** If you type a name that's never been used, it becomes a "guest" user. If you later sign up with that same name, all of those old posts and comments become yours. Names that belong to an account with a password can't be used unless you log in as that person.

**Admins** can edit or delete any post, comment or user, and can make other people admins. The app won't let you remove the last admin.

## Database

| table          | what it holds                                   |
|----------------|-------------------------------------------------|
| `users`        | username, password hash (blank for guests), admin flag |
| `posts`        | title, content, created/updated times           |
| `comments`     | content, which post, which user                 |
| `post_authors` | links users and posts                           |

- posts -> comments: **one-to-many** (deleting a post deletes its comments)
- users -> comments: **one-to-many**
- users <-> posts: **many-to-many** through `post_authors`, so a post can have more than one author

## Routes

| URL | does |
|-----|------|
| `/` or `/posts` | all posts (with search) |
| `/posts/new` | write or upload a post |
| `/posts/<id>` | one post with its comments |
| `/posts/<id>/edit` | edit a post |
| `/posts/<id>/delete` | delete a post (POST) |
| `/posts/<id>/comments` | add a comment (POST) |
| `/comments/<id>/edit` | edit a comment |
| `/comments/<id>/delete` | delete a comment (POST) |
| `/users` | everyone |
| `/users/<id>` | a person's posts and comments |
| `/users/<id>/edit` | change username, password or admin status |
| `/users/<id>/delete` | delete a user (POST) |
| `/register`, `/login`, `/logout` | accounts |
| `/admin` | admin dashboard |
