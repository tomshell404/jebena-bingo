import asyncio
import secrets
from typing import Any, Dict, List, Optional, Set, Tuple

from fastapi import WebSocket
from sqlalchemy import select

from config import settings
from database import async_session_factory
from models import GameCard, GameRound, Transaction, User, utc_now
from transactions_service import get_setting_float

_rng = secrets.SystemRandom()

BINGO_LETTERS = ("B", "I", "N", "G", "O")


def ball_letter(ball: int) -> str:
    if 1 <= ball <= 15:
        return "B"
    if 16 <= ball <= 30:
        return "I"
    if 31 <= ball <= 45:
        return "N"
    if 46 <= ball <= 60:
        return "G"
    return "O"


def generate_bingo_card() -> List[List[Any]]:
    """
    Generates a classic 75-ball 5x5 Bingo card:
    B (1-15), I (16-30), N (31-45, center FREE), G (46-60), O (61-75).
    Returned as 5 rows x 5 columns.
    """
    cols: List[List[Any]] = []
    ranges = [(1, 15), (16, 30), (31, 45), (46, 60), (61, 75)]
    for col_idx, (low, high) in enumerate(ranges):
        nums = _rng.sample(range(low, high + 1), 5)
        if col_idx == 2:
            nums[2] = "FREE"
        cols.append(nums)

    # Transpose to rows[r][c]
    return [[cols[c][r] for c in range(5)] for r in range(5)]


def check_bingo_win(grid: List[List[Any]], drawn: Set[int]) -> Optional[str]:
    """
    Validates 5x5 grid against drawn balls for:
    - Full House
    - Horizontal (any of 5 rows)
    - Vertical (any of 5 columns)
    - Diagonal (main or anti-diagonal)
    - Four Corners
    """
    def marked(val: Any) -> bool:
        return val == "FREE" or val in drawn

    # Full House
    if all(marked(grid[r][c]) for r in range(5) for c in range(5)):
        return "Full House"

    # Horizontal rows
    for r in range(5):
        if all(marked(grid[r][c]) for c in range(5)):
            return f"Row {r + 1}"

    # Vertical columns
    for c in range(5):
        if all(marked(grid[r][c]) for r in range(5)):
            return f"Column {BINGO_LETTERS[c]}"

    # Diagonals
    if all(marked(grid[i][i]) for i in range(5)):
        return "Diagonal (Main)"
    if all(marked(grid[i][4 - i]) for i in range(5)):
        return "Diagonal (Anti)"

    # Four Corners
    if (
        marked(grid[0][0])
        and marked(grid[0][4])
        and marked(grid[4][0])
        and marked(grid[4][4])
    ):
        return "Four Corners"

    return None


class BingoRoom:
    def __init__(self, stake: int):
        self.stake = stake
        self.round_id: Optional[int] = None
        self.status: str = "waiting"  # waiting | countdown | playing | finished
        self.countdown_left: int = settings.LOBBY_COUNTDOWN_SECONDS
        self.commission_pct: float = settings.DEFAULT_HOUSE_COMMISSION_PCT
        self.drawn_balls: List[int] = []
        self.claimed_cards: Dict[int, Dict[str, Any]] = {}
        self.winner_info: Optional[Dict[str, Any]] = None
        self.connections: Set[WebSocket] = set()
        self.lock = asyncio.Lock()
        self._round_task: Optional[asyncio.Task] = None

    async def initialize(self) -> None:
        async with async_session_factory() as session:
            # Close any stale non-finished rounds on fresh server boot
            stale_rounds = (
                await session.scalars(
                    select(GameRound).where(
                        GameRound.stake_amount == self.stake,
                        GameRound.status.in_(["waiting", "countdown", "playing"]),
                    )
                )
            ).all()
            for r in stale_rounds:
                r.status = "finished"
                r.finished_at = utc_now()

            self.commission_pct = await get_setting_float(
                session, "house_commission_pct", settings.DEFAULT_HOUSE_COMMISSION_PCT
            )
            new_round = GameRound(stake_amount=self.stake, status="waiting", drawn_balls=[])
            session.add(new_round)
            await session.commit()
            await session.refresh(new_round)
            self.round_id = new_round.id

    def min_players_to_start(self) -> int:
        return 1 if settings.TEST_MODE else 2

    def net_prize_pool(self) -> float:
        gross = len(self.claimed_cards) * self.stake
        return round(gross * (1.0 - self.commission_pct / 100.0), 2)

    def get_public_state(self, for_telegram_id: Optional[int] = None) -> Dict[str, Any]:
        my_cards = []
        if for_telegram_id is not None:
            for card_num, info in sorted(self.claimed_cards.items()):
                if info["telegram_id"] == for_telegram_id:
                    my_cards.append({"card_number": card_num, "grid": info["grid"]})

        total_pool = self.net_prize_pool()
        return {
            "type": "room_state",
            "stake": self.stake,
            "round_id": self.round_id,
            "status": self.status,
            "countdown_left": self.countdown_left,
            "claimed_numbers": sorted(self.claimed_cards.keys()),
            "player_count": len({c["telegram_id"] for c in self.claimed_cards.values()}),
            "cards_count": len(self.claimed_cards),
            "total_pool": total_pool,
            "drawn_balls": self.drawn_balls,
            "last_ball": self.drawn_balls[-1] if self.drawn_balls else None,
            "last_letter": ball_letter(self.drawn_balls[-1]) if self.drawn_balls else None,
            "winner": self.winner_info,
            "my_cards": my_cards,
        }

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        dead: List[WebSocket] = []
        for ws in list(self.connections):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.connections.discard(ws)

    async def claim_card(self, telegram_id: int, card_number: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        async with self.lock:
            if self.status not in ("waiting", "countdown"):
                return False, "Round already in progress. Wait for the next round.", None
            if not (1 <= card_number <= 700):
                return False, "Invalid card number (must be 1-700).", None
            if card_number in self.claimed_cards:
                return False, f"Card #{card_number} is already taken.", None
            user_cards_count = sum(
                1 for c in self.claimed_cards.values() if c["telegram_id"] == telegram_id
            )
            if user_cards_count >= 4:
                return False, "Maximum 4 cards per round.", None

            async with async_session_factory() as session:
                user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
                if user is None:
                    return False, "User not found.", None
                if user.is_banned:
                    return False, "Account is suspended.", None

                total_available = round(user.main_balance + user.bonus_balance, 2)
                if total_available < self.stake:
                    return False, "Insufficient balance.", None

                # Deduct bonus_balance first, then main_balance
                paid_bonus = min(user.bonus_balance, float(self.stake))
                paid_main = round(float(self.stake) - paid_bonus, 2)
                user.bonus_balance = round(user.bonus_balance - paid_bonus, 2)
                user.main_balance = round(user.main_balance - paid_main, 2)
                user.withdrawable_balance = round(min(user.withdrawable_balance, user.main_balance), 2)
                user.bonus_wagered = round(user.bonus_wagered + float(self.stake), 2)

                # If wagering requirement is satisfied, unlock remaining bonus into withdrawable main balance
                if user.bonus_balance > 0 and user.bonus_wagered >= user.bonus_wager_required:
                    unlocked = round(user.bonus_balance, 2)
                    user.main_balance = round(user.main_balance + unlocked, 2)
                    user.withdrawable_balance = round(user.withdrawable_balance + unlocked, 2)
                    user.bonus_balance = 0.0
                    user.bonus_wager_required = 0.0
                    user.bonus_wagered = 0.0
                    session.add(
                        Transaction(
                            user_id=user.id,
                            type="bonus_unlocked",
                            amount=unlocked,
                            balance_type="main",
                            status="completed",
                            reference_id=f"wager_done_round_{self.round_id}",
                        )
                    )

                grid = generate_bingo_card()
                game_card = GameCard(
                    round_id=self.round_id,
                    user_id=user.id,
                    card_number=card_number,
                    grid_data=grid,
                    stake_paid_main=paid_main,
                    stake_paid_bonus=paid_bonus,
                )
                session.add(game_card)
                session.add(
                    Transaction(
                        user_id=user.id,
                        type="game_stake",
                        amount=-float(self.stake),
                        balance_type="bonus" if paid_main == 0 else "main",
                        status="completed",
                        reference_id=f"round_{self.round_id}_card_{card_number}",
                    )
                )

                db_round = await session.scalar(select(GameRound).where(GameRound.id == self.round_id))
                if db_round:
                    db_round.total_pool = round(db_round.total_pool + self.stake, 2)

                await session.commit()

                self.claimed_cards[card_number] = {
                    "user_id": user.id,
                    "telegram_id": user.telegram_id,
                    "player_name": user.full_name,
                    "phone_number": user.phone_number or "",
                    "grid": grid,
                }
                balances = {
                    "main_balance": user.main_balance,
                    "bonus_balance": user.bonus_balance,
                }

            await self.broadcast(
                {
                    "type": "card_claimed",
                    "card_number": card_number,
                    "claimed_numbers": sorted(self.claimed_cards.keys()),
                    "cards_count": len(self.claimed_cards),
                    "player_count": len({c["telegram_id"] for c in self.claimed_cards.values()}),
                    "total_pool": self.net_prize_pool(),
                }
            )

            # Start countdown if threshold met
            if self.status == "waiting" and len(self.claimed_cards) >= self.min_players_to_start():
                self.status = "countdown"
                self.countdown_left = settings.LOBBY_COUNTDOWN_SECONDS
                if self._round_task is None or self._round_task.done():
                    self._round_task = asyncio.create_task(self._run_round_loop())

            return True, "Card claimed!", {"card_number": card_number, "grid": grid, "balances": balances}

    async def _run_round_loop(self) -> None:
        try:
            # 1. Countdown phase
            while self.countdown_left > 0 and self.status == "countdown":
                await self.broadcast(
                    {
                        "type": "countdown_tick",
                        "countdown_left": self.countdown_left,
                        "status": self.status,
                    }
                )
                await asyncio.sleep(1)
                self.countdown_left -= 1

            if self.status != "countdown":
                return

            # 2. Start Playing phase
            async with self.lock:
                self.status = "playing"
                self.drawn_balls = []
                async with async_session_factory() as session:
                    db_round = await session.scalar(select(GameRound).where(GameRound.id == self.round_id))
                    if db_round:
                        db_round.status = "playing"
                        db_round.started_at = utc_now()
                        await session.commit()

            await self.broadcast({"type": "game_started", "status": "playing"})

            deck = list(range(1, 76))
            _rng.shuffle(deck)

            # 3. Draw 1 ball every BALL_DRAW_INTERVAL_SECONDS
            for ball in deck:
                if self.status != "playing":
                    return

                async with self.lock:
                    if self.status != "playing":
                        return
                    self.drawn_balls.append(ball)
                    current_balls = list(self.drawn_balls)

                async with async_session_factory() as session:
                    db_round = await session.scalar(select(GameRound).where(GameRound.id == self.round_id))
                    if db_round:
                        db_round.drawn_balls = current_balls
                        await session.commit()

                await self.broadcast(
                    {
                        "type": "ball_drawn",
                        "ball": ball,
                        "letter": ball_letter(ball),
                        "drawn_balls": current_balls,
                    }
                )

                # Automatically check all active cards for winners on every drawn ball
                drawn_set = set(current_balls)
                auto_winners: list[Tuple[int, Dict[str, Any], str]] = []
                async with self.lock:
                    if self.status != "playing":
                        return
                    for c_num, c_info in self.claimed_cards.items():
                        pat = check_bingo_win(c_info["grid"], drawn_set)
                        if pat is not None:
                            auto_winners.append((c_num, c_info, pat))

                if auto_winners:
                    await asyncio.sleep(0.6)
                    await self._finalize_winners(auto_winners)
                    return

                await asyncio.sleep(settings.BALL_DRAW_INTERVAL_SECONDS)

            # 4. All 75 balls drawn without claim
            if self.status == "playing":
                async with self.lock:
                    self.status = "finished"
                    async with async_session_factory() as session:
                        db_round = await session.scalar(select(GameRound).where(GameRound.id == self.round_id))
                        if db_round:
                            db_round.status = "finished"
                            db_round.finished_at = utc_now()
                            await session.commit()
                await self.broadcast({"type": "round_ended_no_winner"})
                await asyncio.sleep(5)
                await self._reset_room()

        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[BingoRoom {self.stake}] Loop error: {exc}")

    @staticmethod
    def _mask_phone(raw_phone: str) -> str:
        digits = "".join(ch for ch in (raw_phone or "") if ch.isdigit())
        if digits.startswith("251") and len(digits) >= 12:
            return f"+251{digits[3:5]}XXXX{digits[-2:]}"
        if digits.startswith("0") and len(digits) >= 10:
            return f"+251{digits[1:3]}XXXX{digits[-2:]}"
        if len(digits) >= 9:
            return f"+251{digits[:2]}XXXX{digits[-2:]}"
        if len(raw_phone or "") >= 6:
            return f"{raw_phone[:4]}XXXX{raw_phone[-2:]}"
        return "+251XXXXXX"

    async def _finalize_winner(
        self, card_number: int, card_info: Dict[str, Any], pattern: str
    ) -> Optional[Dict[str, Any]]:
        return await self._finalize_winners([(card_number, card_info, pattern)])

    async def _finalize_winners(
        self, winners_list: list[Tuple[int, Dict[str, Any], str]]
    ) -> Optional[Dict[str, Any]]:
        if not winners_list:
            return None
        async with self.lock:
            if self.status != "playing":
                return None
            self.status = "finished"
            total_pool = round(len(self.claimed_cards) * self.stake, 2)

            async with async_session_factory() as session:
                commission_pct = await get_setting_float(
                    session, "house_commission_pct", settings.DEFAULT_HOUSE_COMMISSION_PCT
                )
                commission = round(total_pool * (commission_pct / 100.0), 2)
                total_prize = round(total_pool - commission, 2)
                per_winner_prize = round(total_prize / len(winners_list), 2)

                for c_num, c_info, _pat in winners_list:
                    winner = await session.scalar(select(User).where(User.id == c_info["user_id"]))
                    if winner:
                        winner.main_balance = round(winner.main_balance + per_winner_prize, 2)
                        winner.withdrawable_balance = round(
                            winner.withdrawable_balance + per_winner_prize, 2
                        )
                        session.add(
                            Transaction(
                                user_id=winner.id,
                                type="game_win",
                                amount=per_winner_prize,
                                balance_type="main",
                                status="completed",
                                reference_id=f"round_{self.round_id}_win_{c_num}",
                            )
                        )

                first_c_num, first_c_info, first_pat = winners_list[0]
                db_round = await session.scalar(select(GameRound).where(GameRound.id == self.round_id))
                if db_round:
                    db_round.status = "finished"
                    db_round.winner_user_id = first_c_info["user_id"]
                    db_round.winner_card_number = first_c_num
                    db_round.win_pattern = first_pat
                    db_round.total_pool = total_pool
                    db_round.house_commission = commission
                    db_round.prize_amount = total_prize
                    db_round.finished_at = utc_now()

                await session.commit()

            winners_payload = [
                {
                    "telegram_id": c_info["telegram_id"],
                    "player_name": c_info["player_name"],
                    "player_phone": self._mask_phone(c_info.get("phone_number") or ""),
                    "card_number": c_num,
                    "pattern": pat,
                    "prize": per_winner_prize,
                    "grid": c_info["grid"],
                }
                for c_num, c_info, pat in winners_list
            ]
            first_w = winners_payload[0]

            self.winner_info = {
                "telegram_id": first_w["telegram_id"],
                "player_name": first_w["player_name"],
                "player_phone": first_w["player_phone"],
                "card_number": first_w["card_number"],
                "pattern": first_w["pattern"],
                "prize": per_winner_prize,
                "total_prize": total_prize,
                "total_pool": total_pool,
                "winner_count": len(winners_payload),
                "winners": winners_payload,
                "grid": first_w["grid"],
                "drawn_balls": list(self.drawn_balls),
            }

        await self.broadcast({"type": "bingo_winner", "winner": self.winner_info})
        asyncio.create_task(self._delayed_reset())
        return self.winner_info

    async def claim_bingo(self, telegram_id: int, card_number: int) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        async with self.lock:
            if self.status != "playing":
                return False, "Game is not currently active.", None
            card_info = self.claimed_cards.get(card_number)
            if not card_info or card_info["telegram_id"] != telegram_id:
                return False, "You do not own this card.", None

            pattern = check_bingo_win(card_info["grid"], set(self.drawn_balls))
            if pattern is None:
                return False, "Not a valid Bingo yet!", None

        winner_info = await self._finalize_winner(card_number, card_info, pattern)
        if winner_info is None:
            return False, "Round already finished.", None
        return True, "BINGO!", winner_info

    async def _delayed_reset(self) -> None:
        await asyncio.sleep(8)
        await self._reset_room()

    async def _reset_room(self) -> None:
        async with self.lock:
            self.status = "waiting"
            self.countdown_left = settings.LOBBY_COUNTDOWN_SECONDS
            self.drawn_balls = []
            self.claimed_cards = {}
            self.winner_info = None

            async with async_session_factory() as session:
                self.commission_pct = await get_setting_float(
                    session, "house_commission_pct", settings.DEFAULT_HOUSE_COMMISSION_PCT
                )
                new_round = GameRound(stake_amount=self.stake, status="waiting", drawn_balls=[])
                session.add(new_round)
                await session.commit()
                await session.refresh(new_round)
                self.round_id = new_round.id

        await self.broadcast(self.get_public_state())


class GameEngineManager:
    def __init__(self):
        self.rooms: Dict[int, BingoRoom] = {
            stake: BingoRoom(stake) for stake in settings.STAKES
        }

    async def start(self) -> None:
        for room in self.rooms.values():
            await room.initialize()

    async def stop(self) -> None:
        for room in self.rooms.values():
            if room._round_task and not room._round_task.done():
                room._round_task.cancel()

    def get_room(self, stake: int) -> Optional[BingoRoom]:
        return self.rooms.get(stake)

    async def refresh_commission(self) -> None:
        async with async_session_factory() as session:
            pct = await get_setting_float(
                session, "house_commission_pct", settings.DEFAULT_HOUSE_COMMISSION_PCT
            )
        for room in self.rooms.values():
            room.commission_pct = pct
            await room.broadcast(
                {
                    "type": "pool_updated",
                    "total_pool": room.net_prize_pool(),
                    "cards_count": len(room.claimed_cards),
                    "player_count": len({c["telegram_id"] for c in room.claimed_cards.values()}),
                }
            )


game_manager = GameEngineManager()
