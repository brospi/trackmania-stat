from datetime import datetime
from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, BigInteger
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, relationship

from app.config import DATABASE_URL


class Base(DeclarativeBase):
    pass


class Player(Base):
    __tablename__ = "players"

    id = Column(Integer, primary_key=True)
    account_id = Column(String(36), unique=True, nullable=False, index=True)
    display_name = Column(String(255), nullable=True)
    zone = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    map_records = relationship("MapRecord", back_populates="player", cascade="all, delete-orphan")
    trophy_snapshots = relationship("TrophySnapshot", back_populates="player", cascade="all, delete-orphan")
    campaign_records = relationship("CampaignMapRecord", back_populates="player", cascade="all, delete-orphan")


class Campaign(Base):
    __tablename__ = "campaigns"

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, unique=True, nullable=False, index=True)
    name = Column(String(255), nullable=False)
    season_uid = Column(String(64), nullable=True)
    start_timestamp = Column(DateTime, nullable=True)
    end_timestamp = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    maps = relationship("CampaignMap", back_populates="campaign", cascade="all, delete-orphan")


class CampaignMap(Base):
    __tablename__ = "campaign_maps"

    id = Column(Integer, primary_key=True)
    campaign_id = Column(Integer, ForeignKey("campaigns.id"), nullable=False, index=True)
    map_uid = Column(String(64), nullable=False, index=True)
    map_name = Column(String(255), nullable=True)
    position = Column(Integer, nullable=False)  # 1-25 typically
    author_time = Column(Integer, nullable=True)  # Medal times in ms
    gold_time = Column(Integer, nullable=True)
    silver_time = Column(Integer, nullable=True)
    bronze_time = Column(Integer, nullable=True)

    campaign = relationship("Campaign", back_populates="maps")
    records = relationship("CampaignMapRecord", back_populates="campaign_map", cascade="all, delete-orphan")

    def get_medal_for_time(self, time_ms: int) -> int:
        """Calculate medal based on player time vs medal times.
        Returns: 4=Author, 3=Gold, 2=Silver, 1=Bronze, 0=None
        """
        if self.author_time and time_ms <= self.author_time:
            return 4
        if self.gold_time and time_ms <= self.gold_time:
            return 3
        if self.silver_time and time_ms <= self.silver_time:
            return 2
        if self.bronze_time and time_ms <= self.bronze_time:
            return 1
        return 0


class CampaignMapRecord(Base):
    __tablename__ = "campaign_map_records"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False, index=True)
    campaign_map_id = Column(Integer, ForeignKey("campaign_maps.id"), nullable=False, index=True)
    time_ms = Column(Integer, nullable=False)
    rank = Column(Integer, nullable=True)
    medal = Column(Integer, nullable=True)  # 0=None, 1=Bronze, 2=Silver, 3=Gold, 4=Author
    fetched_at = Column(DateTime, default=datetime.utcnow, index=True)

    player = relationship("Player", back_populates="campaign_records")
    campaign_map = relationship("CampaignMap", back_populates="records")


class MapRecord(Base):
    __tablename__ = "map_records"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False, index=True)
    map_uid = Column(String(64), nullable=False, index=True)
    map_name = Column(String(255), nullable=True)
    time_ms = Column(Integer, nullable=False)
    rank = Column(Integer, nullable=True)
    medal = Column(Integer, nullable=True)  # 0=None, 1=Bronze, 2=Silver, 3=Gold, 4=Author
    fetched_at = Column(DateTime, default=datetime.utcnow, index=True)

    player = relationship("Player", back_populates="map_records")


class TrophySnapshot(Base):
    __tablename__ = "trophy_snapshots"

    id = Column(Integer, primary_key=True)
    player_id = Column(Integer, ForeignKey("players.id"), nullable=False, index=True)
    trophy_count = Column(BigInteger, nullable=False)
    ranking = Column(Integer, nullable=True)
    fetched_at = Column(DateTime, default=datetime.utcnow, index=True)

    player = relationship("Player", back_populates="trophy_snapshots")


engine = create_async_engine(DATABASE_URL, echo=False)
async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def init_db():
    """Create all tables"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_session() -> AsyncSession:
    """Get a database session"""
    async with async_session() as session:
        yield session
