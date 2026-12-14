import os
import re
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
from datetime import timezone
from zoneinfo import ZoneInfo

from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_login import (
    LoginManager,
    current_user,
    login_required,
    login_user,
    logout_user,
)
from sqlalchemy import func

from models import Comment, Post, User, db


BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)

BLOG_NAME = "Drew's Blog Site"
SITE_TIMEZONE = ZoneInfo("America/Chicago")

ALLOWED_UPLOAD_EXTENSIONS = {".txt", ".md"}
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")

app = Flask(__name__, instance_path=str(INSTANCE_DIR))
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
    SQLALCHEMY_DATABASE_URI=f"sqlite:///{(INSTANCE_DIR / 'blog.db').as_posix()}",
    MAX_CONTENT_LENGTH=1 * 1024 * 1024,
)
db.init_app(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to do that."
login_manager.login_message_category = "warning"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def init_db():
    db.create_all()
    if User.query.filter_by(is_admin=True).count() == 0:
        admin = find_user("admin") or User(username="admin")
        admin.is_admin = True
        admin.set_password(os.environ.get("ADMIN_PASSWORD", "admin123"))
        db.session.add(admin)
        db.session.commit()
        print(" * made an admin account -> admin / admin123 (change the password!)")


# ---- user add-ons ----
def find_user(username):
    # so "Bob" and "bob" count as the same person
    return User.query.filter(func.lower(User.username) == username.strip().lower()).first()


def validate_username(username):
    if not USERNAME_RE.match(username or ""):
        return "Usernames must be 3-30 characters: letters, numbers, dots, dashes or underscores."
    return None


def resolve_author(username):
    if current_user.is_authenticated:
        return current_user, None

    username = (username or "").strip()
    if not username:
        return None, "Please enter a username (or log in)."
    error = validate_username(username)
    if error:
        return None, error

    user = find_user(username)
    if user is None:
        user = User(username=username)
        db.session.add(user)
    elif user.is_registered:
        return None, f'"{user.username}" is a registered account. Please log in to post as that user.'
    return user, None


def resolve_user_list(raw):
    # "alice, bob" -> [alice, bob]
    users, errors = [], []
    for name in [n.strip() for n in (raw or "").split(",") if n.strip()]:
        error = validate_username(name)
        if error:
            errors.append(f'"{name}": {error}')
            continue
        user = find_user(name)
        if user is None:
            user = User(username=name)
            db.session.add(user)
            db.session.flush()
        if user not in users:
            users.append(user)
    return users, errors


def read_upload(file_storage):
    # reads a .txt or .md file and uses the file name as a backup title
    if not file_storage or not file_storage.filename:
        return None, None, None
    path = Path(file_storage.filename)
    if path.suffix.lower() not in ALLOWED_UPLOAD_EXTENSIONS:
        return None, None, "Only .txt or .md files can be uploaded."
    text = file_storage.read().decode("utf-8", errors="replace").strip()
    if not text:
        return None, None, "The uploaded file is empty."
    suggested_title = path.stem.replace("_", " ").replace("-", " ").strip().title()
    return text, suggested_title, None


def safe_next_url(target):
    # only redirect to pages on this site
    if target and target.startswith("/") and not target.startswith("//") and not urlparse(target).netloc:
        return target
    return url_for("index")


def admin_count():
    return User.query.filter_by(is_admin=True).count()


# who's allowed to do what (also used in the templates)
def can_edit_post(post):
    return current_user.is_authenticated and (
        current_user.is_admin or any(a.id == current_user.id for a in post.authors)
    )


def can_edit_comment(comment):
    return current_user.is_authenticated and (
        current_user.is_admin or comment.user_id == current_user.id
    )


def can_manage_user(user):
    return current_user.is_authenticated and (current_user.is_admin or current_user.id == user.id)


@app.context_processor
def inject_permissions():
    return dict(
        blog_name=BLOG_NAME,
        can_edit_post=can_edit_post,
        can_edit_comment=can_edit_comment,
        can_manage_user=can_manage_user,
    )


@app.template_filter("dt")
def format_datetime(value, fmt="%b %d, %Y at %I:%M %p %Z"):
    if not value:
        return ""
    local = value.replace(tzinfo=timezone.utc).astimezone(SITE_TIMEZONE)
    return local.strftime(fmt)


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)

    return wrapped


# ---- CRUD blog post routes ----
@app.route("/")
@app.route("/posts")
def index():
    # home page - every post, newest first (plus a little search box)
    q = request.args.get("q", "").strip()
    query = Post.query
    if q:
        like = f"%{q}%"
        query = query.filter(Post.title.ilike(like) | Post.content.ilike(like))
    posts = query.order_by(Post.created_at.desc()).all()
    return render_template("index.html", posts=posts, q=q)


@app.route("/posts/new", methods=["GET", "POST"])
def new_post():
    # type a post or upload a file
    if request.method == "POST":
        errors = []
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()

        uploaded, suggested_title, upload_error = read_upload(request.files.get("upload"))
        if upload_error:
            errors.append(upload_error)
        if uploaded:
            content = uploaded
            title = title or suggested_title

        if not title:
            errors.append("A title is required.")
        if not content:
            errors.append("Write some content or upload a .txt/.md file.")

        author, author_error = resolve_author(request.form.get("username"))
        if author_error:
            errors.append(author_error)
        coauthors, coauthor_errors = resolve_user_list(request.form.get("coauthors"))
        errors.extend(coauthor_errors)

        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "error")
            return render_template("post_form.html", post=None, form=request.form), 400

        post = Post(title=title[:200], content=content)
        post.authors.append(author)
        for user in coauthors:
            if user not in post.authors:
                post.authors.append(user)
        db.session.add(post)
        db.session.commit()
        flash("Post published!", "success")
        return redirect(url_for("post_detail", post_id=post.id))

    return render_template("post_form.html", post=None, form={})


@app.route("/posts/<int:post_id>")
def post_detail(post_id):
    post = db.get_or_404(Post, post_id)
    return render_template("post_detail.html", post=post, form={})


@app.route("/posts/<int:post_id>/edit", methods=["GET", "POST"])
@login_required
def edit_post(post_id):
    # only the post's authors or admin can edit
    post = db.get_or_404(Post, post_id)
    if not can_edit_post(post):
        abort(403)

    if request.method == "POST":
        errors = []
        title = request.form.get("title", "").strip()
        content = request.form.get("content", "").strip()

        uploaded, suggested_title, upload_error = read_upload(request.files.get("upload"))
        if upload_error:
            errors.append(upload_error)
        if uploaded:
            content = uploaded
            title = title or suggested_title

        if not title:
            errors.append("A title is required.")
        if not content:
            errors.append("Content can't be empty.")

        authors, author_errors = resolve_user_list(request.form.get("authors"))
        errors.extend(author_errors)
        if not authors and not author_errors:
            errors.append("A post needs at least one author.")

        if errors:
            db.session.rollback()
            for e in errors:
                flash(e, "error")
            return render_template("post_form.html", post=post, form=request.form), 400

        post.title = title[:200]
        post.content = content
        post.authors = authors
        db.session.commit()
        flash("Post updated.", "success")
        return redirect(url_for("post_detail", post_id=post.id))

    form = {
        "title": post.title,
        "content": post.content,
        "authors": ", ".join(a.username for a in post.authors),
    }
    return render_template("post_form.html", post=post, form=form)


@app.route("/posts/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id):
    # comments get deleted along with it
    post = db.get_or_404(Post, post_id)
    if not can_edit_post(post):
        abort(403)
    db.session.delete(post)
    db.session.commit()
    flash(f'Deleted "{post.title}".', "success")
    return redirect(url_for("index"))


# ---- CRUD comment routes ----
@app.route("/posts/<int:post_id>/comments", methods=["POST"])
def add_comment(post_id):
    post = db.get_or_404(Post, post_id)
    content = request.form.get("content", "").strip()
    errors = []
    if not content:
        errors.append("Comment can't be empty.")
    author, author_error = resolve_author(request.form.get("username"))
    if author_error:
        errors.append(author_error)

    if errors:
        db.session.rollback()
        for e in errors:
            flash(e, "error")
        return render_template("post_detail.html", post=post, form=request.form), 400

    db.session.add(Comment(content=content, post=post, author=author))
    db.session.commit()
    flash("Comment added.", "success")
    return redirect(url_for("post_detail", post_id=post.id) + "#comments")


@app.route("/comments/<int:comment_id>/edit", methods=["GET", "POST"])
@login_required
def edit_comment(comment_id):
    comment = db.get_or_404(Comment, comment_id)
    if not can_edit_comment(comment):
        abort(403)
    if request.method == "POST":
        content = request.form.get("content", "").strip()
        if not content:
            flash("Comment can't be empty.", "error")
            return render_template("comment_form.html", comment=comment), 400
        comment.content = content
        db.session.commit()
        flash("Comment updated.", "success")
        return redirect(url_for("post_detail", post_id=comment.post_id) + f"#comment-{comment.id}")
    return render_template("comment_form.html", comment=comment)


@app.route("/comments/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id):
    comment = db.get_or_404(Comment, comment_id)
    if not can_edit_comment(comment):
        abort(403)
    post_id = comment.post_id
    db.session.delete(comment)
    db.session.commit()
    flash("Comment deleted.", "success")
    if request.form.get("next"):
        return redirect(safe_next_url(request.form.get("next")))
    return redirect(url_for("post_detail", post_id=post_id) + "#comments")


# ---- CRUD(users) + login / logout ----
@app.route("/users")
def list_users():
    users = User.query.order_by(func.lower(User.username)).all()
    return render_template("users.html", users=users)


@app.route("/users/<int:user_id>")
def user_detail(user_id):
    user = db.get_or_404(User, user_id)
    return render_template("user_detail.html", user=user)


@app.route("/register", methods=["GET", "POST"])
def register():
    # if someone already posted as a guest with this name, signing up claims it
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")
        errors = []
        if validate_username(username):
            errors.append(validate_username(username))
        if len(password) < 6:
            errors.append("Password must be at least 6 characters.")
        if password != confirm:
            errors.append("Passwords don't match.")

        user = find_user(username) if not errors else None
        if user and user.is_registered:
            errors.append("That username is already taken.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("register.html", form=request.form), 400

        if user is None:
            user = User(username=username)
            db.session.add(user)
            message = f"Welcome, {user.username}! Your account is ready."
        else:
            message = f"Welcome, {user.username}! You've claimed your earlier guest posts and comments."
        user.set_password(password)
        db.session.commit()
        login_user(user)
        flash(message, "success")
        return redirect(url_for("index"))

    return render_template("register.html", form={})


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = find_user(username) if username else None
        if user is None or not user.check_password(password):
            flash("Invalid username or password.", "error")
            return render_template("login.html", form=request.form), 401
        login_user(user, remember=bool(request.form.get("remember")))
        flash(f"Logged in as {user.username}.", "success")
        return redirect(safe_next_url(request.args.get("next")))

    return render_template("login.html", form={})


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You've been logged out.", "success")
    return redirect(url_for("index"))


@app.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
def edit_user(user_id):
    # you can edit yourself, admins can edit anyone
    user = db.get_or_404(User, user_id)
    if not can_manage_user(user):
        abort(403)

    if request.method == "POST":
        errors = []
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm", "")

        if validate_username(username):
            errors.append(validate_username(username))
        else:
            existing = find_user(username)
            if existing and existing.id != user.id:
                errors.append("That username is already taken.")
        if password:
            if len(password) < 6:
                errors.append("Password must be at least 6 characters.")
            if password != confirm:
                errors.append("Passwords don't match.")

        want_admin = user.is_admin
        if current_user.is_admin:
            want_admin = bool(request.form.get("is_admin"))
            if user.is_admin and not want_admin and admin_count() <= 1:
                errors.append("You can't remove the last admin.")
            if want_admin and not (user.is_registered or password):
                errors.append("Set a password before making this user an admin.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("user_form.html", user=user, form=request.form), 400

        user.username = username
        if password:
            user.set_password(password)
        user.is_admin = want_admin
        db.session.commit()
        flash("User updated.", "success")
        return redirect(url_for("user_detail", user_id=user.id))

    return render_template("user_form.html", user=user,
                           form={"username": user.username, "is_admin": user.is_admin})


@app.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
def delete_user(user_id):
    # posts they wrote alone get deleted too, shared posts stay
    user = db.get_or_404(User, user_id)
    if not can_manage_user(user):
        abort(403)
    if user.is_admin and admin_count() <= 1:
        flash("You can't delete the last admin.", "error")
        return redirect(url_for("user_detail", user_id=user.id))

    for post in list(user.posts):
        if len(post.authors) == 1:
            db.session.delete(post)

    deleting_self = current_user.id == user.id
    name = user.username
    if deleting_self:
        logout_user()
    db.session.delete(user)
    db.session.commit()
    flash(f'User "{name}" deleted.', "success")
    if deleting_self:
        return redirect(url_for("index"))
    if request.form.get("next"):
        return redirect(safe_next_url(request.form.get("next")))
    return redirect(url_for("list_users"))


# ---- admin dashboard ----
@app.route("/admin")
@admin_required
def admin_dashboard():
    stats = {
        "posts": Post.query.count(),
        "comments": Comment.query.count(),
        "users": User.query.count(),
        "registered": User.query.filter(User.password_hash.isnot(None)).count(),
        "admins": admin_count(),
    }
    users = User.query.order_by(func.lower(User.username)).all()
    recent_posts = Post.query.order_by(Post.created_at.desc()).limit(10).all()
    recent_comments = Comment.query.order_by(Comment.created_at.desc()).limit(10).all()
    return render_template(
        "admin.html",
        stats=stats,
        users=users,
        recent_posts=recent_posts,
        recent_comments=recent_comments,
    )


@app.route("/admin/users/<int:user_id>/toggle-admin", methods=["POST"])
@admin_required
def toggle_admin(user_id):
    user = db.get_or_404(User, user_id)
    if user.is_admin and admin_count() <= 1:
        flash("You can't remove the last admin.", "error")
    elif not user.is_admin and not user.is_registered:
        flash(f"{user.username} is a guest (no password) and can't be an admin.", "error")
    else:
        user.is_admin = not user.is_admin
        db.session.commit()
        flash(f"{user.username} is {'now' if user.is_admin else 'no longer'} an admin.", "success")
    return redirect(url_for("admin_dashboard"))


# ---- error pages ----
@app.errorhandler(403)
def forbidden(_e):
    return render_template("error.html", code=403, message="You don't have permission to do that."), 403


@app.errorhandler(404)
def not_found(_e):
    return render_template("error.html", code=404, message="That page doesn't exist."), 404


@app.errorhandler(413)
def too_large(_e):
    return render_template("error.html", code=413, message="That file is too large (1 MB max)."), 413


with app.app_context():
    init_db()

if __name__ == "__main__":
    app.run(debug=True)
