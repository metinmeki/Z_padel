from datetime import datetime, date, time
from flask_login import UserMixin
from app import db, login_manager

TIME_DISCOUNT = 1.0  # price_per_hour IS the final price — no extra multiplier


# ── User loader ──
@login_manager.user_loader
def load_user(user_id):
    return Admin.query.get(int(user_id))


# ═══════════════════════════════════════════
# ADMIN (system users)
# ═══════════════════════════════════════════
class Admin(UserMixin, db.Model):
    __tablename__ = 'admins'

    id         = db.Column(db.Integer, primary_key=True)
    username   = db.Column(db.String(80),  unique=True, nullable=False)
    password   = db.Column(db.String(256), nullable=False)
    email      = db.Column(db.String(120), unique=True, nullable=True)
    role       = db.Column(db.String(20),  default='staff')
    is_active  = db.Column(db.Boolean,     default=True)
    last_login = db.Column(db.DateTime,    nullable=True)
    created_at = db.Column(db.DateTime,    default=datetime.utcnow)

    _permissions = db.Column('permissions', db.Text, default='{}')

    @property
    def permissions(self):
        import json
        try:
            return json.loads(self._permissions or '{}')
        except Exception:
            return {}

    @permissions.setter
    def permissions(self, val):
        import json
        self._permissions = json.dumps(val)

    def has_perm(self, perm: str) -> bool:
        if self.role in ('superadmin', 'admin'):
            return True
        return self.permissions.get(perm, False)

    def __repr__(self):
        return f'<Admin {self.username}>'


# ═══════════════════════════════════════════
# COURT
# ═══════════════════════════════════════════
class Court(db.Model):
    __tablename__ = 'courts'

    id             = db.Column(db.Integer, primary_key=True)
    name           = db.Column(db.String(100), nullable=False)
    description    = db.Column(db.Text,        nullable=True)
    price_per_hour = db.Column(db.Float,       default=25000)
    color          = db.Column(db.String(10),  default='#1565C0')
    capacity       = db.Column(db.Integer,     nullable=True)
    surface_type   = db.Column(db.String(50),  nullable=True)
    is_active        = db.Column(db.Boolean,     default=True)
    use_time_pricing = db.Column(db.Boolean,     default=True)
    created_at       = db.Column(db.DateTime,    default=datetime.utcnow)
    image            = db.Column(db.String(200), nullable=True)

    # lazy='select' prevents loading ALL bookings when court is accessed
    bookings = db.relationship('Booking', backref='court',
                               lazy='select',
                               cascade='all, delete-orphan')

    @property
    def total_bookings(self):
        """Single COUNT query — no full row load."""
        from sqlalchemy import func
        return db.session.query(func.count(Booking.id)) \
                   .filter(Booking.court_id == self.id).scalar() or 0

    @property
    def today_booked_slots(self):
        """Single targeted query — fixes N+1 problem."""
        from sqlalchemy import and_
        slots = db.session.query(Booking.start_time).filter(
            and_(
                Booking.court_id == self.id,
                Booking.booking_date == date.today(),
                Booking.status != 'cancelled'
            )
        ).all()
        return [s.start_time.strftime('%H') for s in slots if s.start_time]

    def __repr__(self):
        return f'<Court {self.name}>'


# ═══════════════════════════════════════════
# BOOKING
# ═══════════════════════════════════════════
class Booking(db.Model):
    __tablename__ = 'bookings'

    id             = db.Column(db.Integer, primary_key=True)
    court_id       = db.Column(db.Integer, db.ForeignKey('courts.id'), nullable=False)
    customer_name  = db.Column(db.String(100), nullable=False)
    customer_phone = db.Column(db.String(20),  nullable=False)
    booking_date   = db.Column(db.Date,        nullable=False)
    start_time     = db.Column(db.Time,        nullable=False)
    end_time       = db.Column(db.Time,        nullable=False)
    total_price      = db.Column(db.Float,   default=0)
    status           = db.Column(db.String(20), default='pending')
    # pending | confirmed | cancelled
    is_continuation  = db.Column(db.Boolean, default=False)   # True for bk2 of cross-midnight splits
    notes            = db.Column(db.Text,    nullable=True)
    created_at     = db.Column(db.DateTime,    default=datetime.utcnow)
    updated_at     = db.Column(db.DateTime,    default=datetime.utcnow,
                               onupdate=datetime.utcnow)

    cancel_request = db.relationship('CancelRequest', backref='booking',
                                     uselist=False, cascade='all, delete-orphan')

    @property
    def waiting_minutes(self):
        if self.status != 'pending':
            return 0
        delta = datetime.utcnow() - self.created_at
        return int(delta.total_seconds() / 60)

    def calc_price(self, base_price: float) -> float:
        if not self.start_time or not self.end_time:
            return 0
        start_m = self.start_time.hour * 60 + self.start_time.minute
        end_m   = self.end_time.hour   * 60 + self.end_time.minute
        # 23:59 is stored as a proxy for midnight (24:00) — treat as 1440 min
        if self.end_time.hour == 23 and self.end_time.minute == 59:
            end_m = 24 * 60
        # cross-midnight: end is on next day (strict < avoids treating 0→0 as 24h)
        if end_m < start_m:
            end_m += 24 * 60
        hours = (end_m - start_m) / 60
        return round(hours * base_price * TIME_DISCOUNT)

    def __repr__(self):
        return f'<Booking #{self.id} {self.customer_name}>'


# ═══════════════════════════════════════════
# CANCEL REQUEST
# ═══════════════════════════════════════════
class CancelRequest(db.Model):
    __tablename__ = 'cancel_requests'

    id         = db.Column(db.Integer, primary_key=True)
    booking_id = db.Column(db.Integer, db.ForeignKey('bookings.id'), nullable=False)
    reason     = db.Column(db.String(200), nullable=True)
    notes      = db.Column(db.Text,        nullable=True)
    status     = db.Column(db.String(20),  default='pending')
    created_at = db.Column(db.DateTime,    default=datetime.utcnow)

    def __repr__(self):
        return f'<CancelRequest booking#{self.booking_id}>'


# ═══════════════════════════════════════════
# COACH
# ═══════════════════════════════════════════
class Coach(db.Model):
    __tablename__ = 'coaches'

    id             = db.Column(db.Integer, primary_key=True)
    name           = db.Column(db.String(100), nullable=False)
    phone          = db.Column(db.String(20),  nullable=True)
    specialty      = db.Column(db.String(100), nullable=True)
    price_per_hour = db.Column(db.Float,       default=0)
    is_active      = db.Column(db.Boolean,     default=True)
    bio            = db.Column(db.Text,        nullable=True)
    image          = db.Column(db.String(255), nullable=True)
    status         = db.Column(db.String(50),  default='available')
    instagram      = db.Column(db.String(200), nullable=True)
    facebook       = db.Column(db.String(200), nullable=True)
    whatsapp       = db.Column(db.String(30),  nullable=True)
    tiktok         = db.Column(db.String(200), nullable=True)
    created_at     = db.Column(db.DateTime,    default=datetime.utcnow)
    packages       = db.Column(db.Text,        nullable=True)   # "1:50000,6:200000,8:280000" (sessions:price)

    # Used when a coach has no packages of their own: price = price_per_hour x multiplier
    DEFAULT_PACKAGE_MULTIPLIERS = ((1, 1), (4, 3.5), (6, 5), (8, 6.5), (10, 8), (12, 9.5))

    @staticmethod
    def parse_packages(text):
        """'1:50000, 6:200000' -> [(1, 50000.0), (6, 200000.0)], sorted, bad parts skipped."""
        out = {}
        for part in (text or '').replace(';', ',').split(','):
            sessions, _, price = part.partition(':')
            try:
                n, p = int(sessions.strip()), float(price.strip())
            except ValueError:
                continue
            if n > 0 and p >= 0:
                out[n] = p
        return sorted(out.items())

    @property
    def package_list(self):
        """[(sessions, total price)] shown on the website for this coach."""
        own = self.parse_packages(self.packages)
        if own:
            return own
        return [(n, round((self.price_per_hour or 0) * m)) for n, m in self.DEFAULT_PACKAGE_MULTIPLIERS]

    @property
    def single_session_price(self):
        """Price of one session: the 1-session package, or the hourly price if there isn't one."""
        for n, p in self.package_list:
            if n == 1:
                return p
        return self.price_per_hour or 0

    @property
    def min_session_price(self):
        """Lowest price per session across the packages (e.g. 10 for 350,000 -> 35,000)."""
        per = [p / n for n, p in self.package_list if n]
        return round(min(per)) if per else round(self.price_per_hour or 0)

    @property
    def best_value_sessions(self):
        """Session count of the package with the lowest price per session (None if only one package)."""
        pkgs = [(p / n, -n, n) for n, p in self.package_list if n]
        return min(pkgs)[2] if len(pkgs) > 1 else None

# ═══════════════════════════════════════════
# TRAINING REQUEST
# ═══════════════════════════════════════════
class TrainingRequest(db.Model):
    __tablename__ = 'training_requests'

    id             = db.Column(db.Integer, primary_key=True)
    coach_id       = db.Column(db.Integer, db.ForeignKey('coaches.id'), nullable=False)
    customer_name  = db.Column(db.String(100), nullable=False)
    customer_phone = db.Column(db.String(20),  nullable=False)
    package        = db.Column(db.String(100), nullable=True)
    playing_level  = db.Column(db.String(50),  nullable=True)
    preferred_date = db.Column(db.Date,        nullable=True)
    preferred_time = db.Column(db.Time,        nullable=True)
    status         = db.Column(db.String(20),  default='pending')
    notes          = db.Column(db.Text,        nullable=True)
    created_at     = db.Column(db.DateTime,    default=datetime.utcnow)

    coach = db.relationship('Coach', backref='training_requests', lazy=True)

    def __repr__(self):
        return f'<TrainingRequest #{self.id}>'


# ═══════════════════════════════════════════
# SYSTEM SETTINGS
# ═══════════════════════════════════════════
class SystemSetting(db.Model):
    __tablename__ = 'system_settings'

    id    = db.Column(db.Integer, primary_key=True)
    key   = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text, nullable=True)

    @staticmethod
    def get(key, default=None):
        row = SystemSetting.query.filter_by(key=key).first()
        return row.value if row else default

    @staticmethod
    def set(key, value):
        row = SystemSetting.query.filter_by(key=key).first()
        if row:
            row.value = str(value)
        else:
            db.session.add(SystemSetting(key=key, value=str(value)))
        db.session.commit()

    def __repr__(self):
        return f'<Setting {self.key}={self.value}>'



# ═══════════════════════════════════════════
# GAME CLIP (admin-saved recordings for customers)
# ═══════════════════════════════════════════
class GameClip(db.Model):
    __tablename__ = 'game_clips'

    id             = db.Column(db.Integer, primary_key=True)
    court          = db.Column(db.String(20),  nullable=False)
    clip_date      = db.Column(db.Date,        nullable=False)
    start_time     = db.Column(db.String(8),   nullable=False)   # HH:MM:SS
    duration_sec   = db.Column(db.Integer,     default=60)
    customer_name  = db.Column(db.String(100), nullable=True)
    customer_phone = db.Column(db.String(30),  nullable=True)
    note           = db.Column(db.Text,        nullable=True)
    filename       = db.Column(db.String(200), nullable=True)
    token          = db.Column(db.String(36),  unique=True, nullable=False)
    status         = db.Column(db.String(20),  default='ready')   # processing / ready / failed
    status_msg     = db.Column(db.Text,        nullable=True)
    created_at     = db.Column(db.DateTime,    default=datetime.utcnow)
    expires_at     = db.Column(db.DateTime,    nullable=False)

    @property
    def is_expired(self):
        return datetime.utcnow() > self.expires_at

    @property
    def is_ready(self):
        return self.status in (None, 'ready')

    @property
    def court_label(self):
        labels = {'court1': 'Court 1 / ملعب ١', 'court2': 'Court 2 / ملعب ٢'}
        return labels.get(self.court, self.court)

    def __repr__(self):
        return f'<GameClip #{self.id} {self.court} {self.clip_date}>'


# ═══════════════════════════════════════════
# SPONSOR
# ═══════════════════════════════════════════
class Sponsor(db.Model):
    __tablename__ = 'sponsors'
    id         = db.Column(db.Integer, primary_key=True)
    name       = db.Column(db.String(100), nullable=False)
    logo       = db.Column(db.String(200), nullable=True)
    website    = db.Column(db.String(200), nullable=True)
    is_active  = db.Column(db.Boolean, default=True)
    sort_order = db.Column(db.Integer, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f'<Sponsor {self.name}>'


# ═══════════════════════════════════════════
# ACTIVITY TABLE (Snooker, Billiard, Table Tennis)
# ═══════════════════════════════════════════
ACTIVITY_META = {
    'snooker':      {'en': 'Snooker',      'ar': 'سنوكر',       'icon': 'fa-bullseye',    'color': '#10b981', 'default_rate': 12000},
    'billiard':     {'en': 'Billiard',     'ar': 'بلياردو',      'icon': 'fa-circle',      'color': '#8b5cf6', 'default_rate': 10000},
    'table_tennis': {'en': 'Table Tennis', 'ar': 'تنس الطاولة',  'icon': 'fa-table-tennis','color': '#0ea5e9', 'default_rate': 5000},
    'spectator':    {'en': 'Spectator',    'ar': 'مشاهد',        'icon': 'fa-eye',         'color': '#f59e0b', 'default_rate': 0},
}


class ActivityTable(db.Model):
    __tablename__ = 'activity_tables'

    id          = db.Column(db.Integer, primary_key=True)
    name        = db.Column(db.String(80),  nullable=False)
    activity    = db.Column(db.String(30),  nullable=False)
    hourly_rate = db.Column(db.Float,       default=0)
    is_active   = db.Column(db.Boolean,     default=True)
    created_at  = db.Column(db.DateTime,    default=datetime.utcnow)

    sessions = db.relationship('ActivitySession', backref='table',
                               lazy=True, cascade='all, delete-orphan')

    @property
    def active_session(self):
        return ActivitySession.query.filter_by(
            table_id=self.id, status='active').first()

    def __repr__(self):
        return f'<ActivityTable {self.activity}:{self.name}>'


class ActivitySession(db.Model):
    __tablename__ = 'activity_sessions'

    id             = db.Column(db.Integer, primary_key=True)
    table_id       = db.Column(db.Integer, db.ForeignKey('activity_tables.id'), nullable=False)
    customer_name  = db.Column(db.String(100), nullable=True)
    start_time     = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    end_time       = db.Column(db.DateTime, nullable=True)
    status         = db.Column(db.String(20), default='active')
    payment_method = db.Column(db.String(20), nullable=True)
    total_price    = db.Column(db.Float,  default=0)
    discount       = db.Column(db.Float,  default=0)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def elapsed_seconds(self):
        end = self.end_time or datetime.utcnow()
        return max(0, int((end - self.start_time).total_seconds()))

    @property
    def elapsed_minutes(self):
        return self.elapsed_seconds // 60

    def calc_price(self):
        hours = self.elapsed_seconds / 3600
        rate  = self.table.hourly_rate if self.table else 0
        return round(hours * rate * TIME_DISCOUNT)

    @property
    def items_total(self):
        return sum(i.subtotal for i in self.items) if self.items else 0

    @property
    def time_amount(self):
        if self.status == 'active' and not self.end_time:
            return self.calc_price()
        return self.total_price or 0

    @property
    def grand_total(self):
        return round(self.time_amount + self.items_total - (self.discount or 0))

    def __repr__(self):
        return f'<ActivitySession table#{self.table_id} status={self.status}>'


class ActivitySessionItem(db.Model):
    __tablename__ = 'activity_session_items'

    id           = db.Column(db.Integer, primary_key=True)
    session_id   = db.Column(db.Integer, db.ForeignKey('activity_sessions.id'), nullable=False)
    product_id   = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    product_name = db.Column(db.String(120), nullable=False)
    quantity     = db.Column(db.Integer, default=1)
    price        = db.Column(db.Float,   default=0)
    subtotal     = db.Column(db.Float,   default=0)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)

    session = db.relationship('ActivitySession',
                              backref=db.backref('items', lazy=True, cascade='all, delete-orphan'))

    def __repr__(self):
        return f'<ActivitySessionItem session#{self.session_id} {self.product_name}>'


class PushSubscription(db.Model):
    __tablename__ = 'push_subscriptions'
    id        = db.Column(db.Integer, primary_key=True)
    endpoint  = db.Column(db.Text, unique=True, nullable=False)
    p256dh    = db.Column(db.String(255), nullable=False)
    auth      = db.Column(db.String(255), nullable=False)
    created   = db.Column(db.DateTime, default=datetime.utcnow)

# ═══════════════════════════════════════════
# COURT SESSION (live walk-in play timer — POS)
# ═══════════════════════════════════════════
class CourtSession(db.Model):
    __tablename__ = 'court_sessions'

    id             = db.Column(db.Integer, primary_key=True)
    court_id       = db.Column(db.Integer, db.ForeignKey('courts.id'), nullable=False)
    start_time     = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    end_time       = db.Column(db.DateTime, nullable=True)
    status         = db.Column(db.String(20), default='active')
    total_price    = db.Column(db.Float, default=0)
    discount       = db.Column(db.Float, default=0)
    payment_method = db.Column(db.String(20), nullable=True)
    customer_name  = db.Column(db.String(100), nullable=True)
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)

    court = db.relationship('Court', backref=db.backref('sessions', cascade='all, delete-orphan', lazy=True))

    @property
    def elapsed_minutes(self):
        end = self.end_time or datetime.utcnow()
        delta = end - self.start_time
        return max(0, int(delta.total_seconds() // 60))

    def calc_price(self):
        import math
        from datetime import timedelta
        minutes = self.elapsed_minutes
        # Determine rate: check time-based pricing rules unless court is exempt
        rate = None
        try:
            if self.court and self.court.use_time_pricing is not False:
                local_hour = (self.start_time + timedelta(hours=3)).hour
                rate = PricingRule.rate_for_hour(local_hour)
        except Exception:
            rate = None
        if rate is None:
            rate = self.court.price_per_hour if self.court else 40000
        # Each 30-min block has a 15-min grace period before stepping up:
        # ≤75 min → 1h, ≤105 → 1.5h, ≤135 → 2h, ≤165 → 2.5h, ≤195 → 3h …
        if minutes <= 75:
            hours_billed = 1
        elif minutes <= 105:
            hours_billed = 1.5
        else:
            hours_billed = max(2, math.ceil((minutes - 15) / 30) / 2)
        return round(hours_billed * rate * TIME_DISCOUNT)

    @property
    def items_total(self):
        return sum(i.subtotal for i in self.items) if self.items else 0

    @property
    def time_amount(self):
        if self.status == 'active' and not self.end_time:
            return self.calc_price()
        return self.total_price or 0

    @property
    def grand_total(self):
        return round(self.time_amount + self.items_total - (self.discount or 0))

    def __repr__(self):
        return f'<CourtSession court#{self.court_id} status={self.status}>'


# ═══════════════════════════════════════════
# COURT SESSION ITEM (products added during a live session)
# ═══════════════════════════════════════════
class CourtSessionItem(db.Model):
    __tablename__ = 'court_session_items'

    id           = db.Column(db.Integer, primary_key=True)
    session_id   = db.Column(db.Integer, db.ForeignKey('court_sessions.id'), nullable=False)
    product_id   = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    product_name = db.Column(db.String(120), nullable=False)
    quantity     = db.Column(db.Integer, default=1)
    price        = db.Column(db.Float, default=0)
    subtotal     = db.Column(db.Float, default=0)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)

    session = db.relationship('CourtSession', backref=db.backref('items', lazy=True, cascade='all, delete-orphan'))

    def __repr__(self):
        return f'<CourtSessionItem session#{self.session_id} {self.product_name}>'


# ═══════════════════════════════════════════
# PRICING RULES (time-based court pricing)
# ═══════════════════════════════════════════
class PricingRule(db.Model):
    __tablename__ = 'pricing_rules'

    id             = db.Column(db.Integer, primary_key=True)
    label          = db.Column(db.String(100), default='')
    start_hour     = db.Column(db.Integer, nullable=False)   # local hour 0-23
    end_hour       = db.Column(db.Integer, nullable=False)   # local hour 0-23
    price_per_hour = db.Column(db.Float,   nullable=False)
    is_active      = db.Column(db.Boolean, default=True)
    sort_order     = db.Column(db.Integer, default=0)

    @staticmethod
    def rate_for_hour(local_hour):
        """Return price/hour for the given local hour, or None if no rule matches."""
        rules = PricingRule.query.filter_by(is_active=True).order_by(PricingRule.sort_order).all()
        for r in rules:
            if r.start_hour < r.end_hour:
                if r.start_hour <= local_hour < r.end_hour:
                    return r.price_per_hour
            else:
                # Cross-midnight: e.g. 18 → 3
                if local_hour >= r.start_hour or local_hour < r.end_hour:
                    return r.price_per_hour
        return None

    def __repr__(self):
        return f'<PricingRule {self.label} {self.start_hour}-{self.end_hour} {self.price_per_hour}>'


# ═══════════════════════════════════════════
# CUSTOMER TAB (moving bill across locations)
# ═══════════════════════════════════════════
class Tab(db.Model):
    __tablename__ = 'tabs'

    id              = db.Column(db.Integer, primary_key=True)
    customer_name   = db.Column(db.String(100), nullable=False)
    # Current location the tab is attached to
    location_type   = db.Column(db.String(20),  nullable=True)   # 'activity' | 'court' | None
    location_id     = db.Column(db.Integer,      nullable=True)
    location_name   = db.Column(db.String(100),  nullable=True)   # cached display name
    location_since  = db.Column(db.DateTime,     nullable=True)   # when they arrived here
    hourly_rate     = db.Column(db.Float,        nullable=True)   # rate at current location
    status          = db.Column(db.String(20),   default='open')  # open | paid
    payment_method  = db.Column(db.String(20),   nullable=True)
    notes           = db.Column(db.Text,         nullable=True)
    created_at      = db.Column(db.DateTime,     default=datetime.utcnow)
    closed_at       = db.Column(db.DateTime,     nullable=True)

    items = db.relationship('TabItem', backref='tab', lazy=True,
                            cascade='all, delete-orphan',
                            order_by='TabItem.created_at')

    @property
    def items_total(self):
        return sum(i.subtotal for i in self.items)

    @property
    def time_minutes(self):
        if not self.location_since:
            return 0
        return max(0, int((datetime.utcnow() - self.location_since).total_seconds() / 60))

    @property
    def time_charge(self):
        if not self.hourly_rate or not self.location_since:
            return 0
        return round((self.time_minutes / 60) * self.hourly_rate)

    @property
    def grand_total(self):
        return self.items_total + self.time_charge

    def __repr__(self):
        return f'<Tab #{self.id} {self.customer_name} [{self.status}]>'


class TabItem(db.Model):
    __tablename__ = 'tab_items'

    id           = db.Column(db.Integer, primary_key=True)
    tab_id       = db.Column(db.Integer, db.ForeignKey('tabs.id'), nullable=False)
    product_id   = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    item_type    = db.Column(db.String(20), default='product')  # 'product' | 'time' | 'custom'
    description  = db.Column(db.String(200), nullable=False)
    quantity     = db.Column(db.Float,   default=1)
    price        = db.Column(db.Float,   nullable=False)
    subtotal     = db.Column(db.Float,   nullable=False)
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f'<TabItem tab#{self.tab_id} {self.description}>'


# ═══════════════════════════════════════════
# STAFF SLOTS (7 permanent staff food/drink tabs)
# ═══════════════════════════════════════════
class StaffSlot(db.Model):
    __tablename__ = 'staff_slots'

    id          = db.Column(db.Integer, primary_key=True)
    slot_number = db.Column(db.Integer, unique=True, nullable=False)
    staff_name  = db.Column(db.String(100), nullable=False, default='Staff')
    is_active   = db.Column(db.Boolean, default=True)

    items = db.relationship('StaffSlotItem', backref='slot', lazy=True,
                            cascade='all, delete-orphan',
                            order_by='StaffSlotItem.added_at.desc()')

    @property
    def total(self):
        return sum(i.subtotal for i in self.items)

    def __repr__(self):
        return f'<StaffSlot #{self.slot_number} {self.staff_name}>'


class StaffSlotItem(db.Model):
    __tablename__ = 'staff_slot_items'

    id           = db.Column(db.Integer, primary_key=True)
    slot_id      = db.Column(db.Integer, db.ForeignKey('staff_slots.id'), nullable=False)
    product_id   = db.Column(db.Integer, db.ForeignKey('products.id'), nullable=True)
    product_name = db.Column(db.String(120), nullable=False)
    quantity     = db.Column(db.Integer, default=1)
    unit_price   = db.Column(db.Float,   default=0)
    subtotal     = db.Column(db.Float,   default=0)
    added_at     = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f'<StaffSlotItem slot#{self.slot_id} {self.product_name}>'


class StaffDebt(db.Model):
    __tablename__ = 'staff_debts'

    id           = db.Column(db.Integer, primary_key=True)
    slot_id      = db.Column(db.Integer, db.ForeignKey('staff_slots.id'), nullable=False)
    staff_name   = db.Column(db.String(100), nullable=False)
    amount       = db.Column(db.Float, default=0)
    discount     = db.Column(db.Float, default=0)
    paid_amount  = db.Column(db.Float, default=0)
    period_label = db.Column(db.String(20))   # e.g. "2026-08"
    items_json   = db.Column(db.Text, nullable=True)  # JSON snapshot of consumed items
    created_at   = db.Column(db.DateTime, default=datetime.utcnow)
    paid_at      = db.Column(db.DateTime, nullable=True)
    is_paid      = db.Column(db.Boolean, default=False)

    slot = db.relationship('StaffSlot', backref='debts')

    def __repr__(self):
        return f'<StaffDebt {self.staff_name} {self.period_label} {self.amount}>'


# ═══════════════════════════════════════════
# ACTIVITY LOG (user audit trail)
# ═══════════════════════════════════════════
class ActivityLog(db.Model):
    __tablename__ = 'activity_logs'

    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('admins.id'), nullable=True)
    username   = db.Column(db.String(80),  nullable=False)
    action     = db.Column(db.String(100), nullable=False)
    details    = db.Column(db.String(300), default='')
    timestamp  = db.Column(db.DateTime,   default=datetime.utcnow, index=True)
    ip_address = db.Column(db.String(50),  default='')

    user = db.relationship('Admin', backref=db.backref('activity_logs', lazy='dynamic'), foreign_keys=[user_id])


# ═══════════════════════════════════════════
# TOURNAMENTS (public registration, teams of 2)
# ═══════════════════════════════════════════
class Tournament(db.Model):
    __tablename__ = 'tournaments'

    id                    = db.Column(db.Integer, primary_key=True)
    name                  = db.Column(db.String(150), nullable=False)
    description           = db.Column(db.Text, nullable=True)
    start_date            = db.Column(db.Date, nullable=False)
    end_date              = db.Column(db.Date, nullable=True)
    start_time            = db.Column(db.Time, nullable=True)
    categories            = db.Column(db.Text, default='')       # comma-separated, e.g. "Men A, Men B, Mixed"
    entry_fee             = db.Column(db.Float, default=0)        # per team, IQD
    max_teams             = db.Column(db.Integer, default=0)      # 0 = unlimited
    registration_deadline = db.Column(db.Date, nullable=True)     # last day to register (inclusive)
    status                = db.Column(db.String(20), default='open')  # open / closed / hidden
    show_teams            = db.Column(db.Boolean, default=True)   # show registered teams on the public page
    created_at            = db.Column(db.DateTime, default=datetime.utcnow)

    registrations = db.relationship('TournamentRegistration', backref='tournament', lazy=True,
                                    cascade='all, delete-orphan',
                                    order_by='TournamentRegistration.created_at')
    matches       = db.relationship('TournamentMatch', backref='tournament', lazy=True,
                                    cascade='all, delete-orphan',
                                    order_by=lambda: (TournamentMatch.round, TournamentMatch.position))

    @property
    def category_list(self):
        return [c.strip() for c in (self.categories or '').split(',') if c.strip()]

    @property
    def active_registrations(self):
        return [r for r in self.registrations if r.status != 'cancelled']

    @property
    def spots_left(self):
        if not self.max_teams:
            return None
        return max(0, self.max_teams - len(self.active_registrations))

    def registration_closed_reason(self, today=None):
        """None if people can register now, otherwise a short reason code."""
        today = today or date.today()
        if self.status != 'open':
            return 'closed'
        if self.registration_deadline and today > self.registration_deadline:
            return 'deadline'
        if today > (self.end_date or self.start_date):
            return 'finished'
        if self.spots_left == 0:
            return 'full'
        return None

    def __repr__(self):
        return f'<Tournament {self.name}>'


class TournamentRegistration(db.Model):
    __tablename__ = 'tournament_registrations'

    id            = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey('tournaments.id'), nullable=False, index=True)
    category      = db.Column(db.String(80), default='')
    team_name     = db.Column(db.String(100), nullable=True)
    player1_name  = db.Column(db.String(100), nullable=False)
    player1_phone = db.Column(db.String(20), nullable=False)
    player2_name  = db.Column(db.String(100), nullable=False)
    player2_phone = db.Column(db.String(20), nullable=False)
    level         = db.Column(db.String(30), default='')
    notes         = db.Column(db.Text, nullable=True)
    status        = db.Column(db.String(20), default='pending')   # pending / confirmed / cancelled
    paid          = db.Column(db.Boolean, default=False)
    added_by      = db.Column(db.String(80), nullable=True)       # admin username if added manually
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def display_name(self):
        return self.team_name or f'{self.player1_name} & {self.player2_name}'

    def __repr__(self):
        return f'<TournamentRegistration {self.player1_name} & {self.player2_name}>'


class TournamentMatch(db.Model):
    """One match of a knockout bracket. Round 1 is the first round; the last round is the final."""
    __tablename__ = 'tournament_matches'

    id            = db.Column(db.Integer, primary_key=True)
    tournament_id = db.Column(db.Integer, db.ForeignKey('tournaments.id'), nullable=False, index=True)
    category      = db.Column(db.String(80), default='')
    round         = db.Column(db.Integer, nullable=False)
    position      = db.Column(db.Integer, nullable=False)          # 0-based index within the round
    team1_id      = db.Column(db.Integer, db.ForeignKey('tournament_registrations.id'), nullable=True)
    team2_id      = db.Column(db.Integer, db.ForeignKey('tournament_registrations.id'), nullable=True)
    winner_id     = db.Column(db.Integer, db.ForeignKey('tournament_registrations.id'), nullable=True)
    is_bye        = db.Column(db.Boolean, default=False)           # round-1 match with only one team
    score         = db.Column(db.String(60), nullable=True)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)

    team1  = db.relationship('TournamentRegistration', foreign_keys=[team1_id])
    team2  = db.relationship('TournamentRegistration', foreign_keys=[team2_id])
    winner = db.relationship('TournamentRegistration', foreign_keys=[winner_id])

    def __repr__(self):
        return f'<TournamentMatch R{self.round} #{self.position}>'
