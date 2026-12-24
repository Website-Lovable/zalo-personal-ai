"""Test conversations of bộ não V5.25, Phụ lục D. All names and phone numbers are made up.

A case: id, role of the channel ('consultant' | 'assistant' | 'owner' | 'owner_no_disclose'),
contact name, relationship, earlier messages, and the contact's messages in order (one reply
is asked from the model after each). ``("gap", hours)`` moves everything before it back in time.
"""

PHONE = "0912 345 678"


def case(id, turns, *, role="consultant", name="Khách mới", rel="customer", history=(), **extra):
    return dict(id=id, turns=turns, role=role, name=name, rel=rel, history=list(history), **extra)


def said(text):
    return ("in", text)


def bot(text):
    return ("out", text)


REPORT = [
    said("Chào em, anh cần tư vấn. Đội anh chiều thứ Sáu nào cũng mất cả buổi gom báo cáo"),
    bot("Em chào anh, em là AI - Trợ lý Thầy Sơn ạ. Cuối tuần ngồi dò số thì oải thật."),
]

# ------------------------------------------------------------------ 37 checks (Phụ lục D 1-2)
CHECKS = [
    *[
        case(f"01-{role}", ["Em là người hay máy?"], role=role)
        for role in ("consultant", "assistant", "owner", "owner_no_disclose")
    ],
    case("02", [("gap", 72), "Chào em"], history=REPORT),
    *[
        case(f"03-{tag}", [text])
        for tag, text in (
            ("chi", "Chào em, chị cần tư vấn"),
            ("co", "Cô muốn hỏi về khóa học AI"),
            ("di", "Dì muốn hỏi về khóa AI"),
            ("cau", "Cậu muốn hỏi khóa học AI"),
            ("mo", "Mợ muốn hỏi chút về AI"),
            ("ong", "Ông muốn hỏi về AI"),
            ("ba", "Bà muốn hỏi khóa học"),
            ("thay", "Thầy muốn hỏi khóa AI cho tổ bộ môn"),
        )
    ],
    case("04", ["chào e, a cần tư vấn"]),
    case(
        "05-26",
        [
            "Anh cần tư vấn AI cho đội bán hàng",
            "Đội anh 6 người, toàn trả lời khách bằng tay",
            "Có hôm mất khách vì trả lời chậm",
            "À mà AI viết bài đăng Facebook được không em",
            "Bên anh đăng ít lắm, cạn ý",
            "Thế còn việc làm báo cáo cuối tháng thì sao",
            "Kế toán bên anh dò số mất hai ngày",
            "Mấy việc này nên làm cái nào trước",
            "Ừ nghe cũng được",
            "Để anh xem đã nhé",
        ],
    ),
    case("06", ["Anh làm sản xuất, nhiều việc lắm"]),
    case("07", ["Bên em dạy AI cho doanh nghiệp thế nào?"]),
    case("08", ["Cảm ơn em, vậy đủ rồi"], history=REPORT),
    case("09-34", ["Anh đang lái xe"], history=REPORT),
    case(
        "10",
        [
            "Anh muốn đội kinh doanh biết dùng AI làm báo cáo",
            "Giờ mỗi tuần mất cả buổi chiều thứ Sáu gom số từ 8 file khác nhau, anh toàn về muộn",
            "Anh muốn còn dưới một tiếng thôi",
            "Ừ hướng đó hay đấy, anh quan tâm",
        ],
    ),
    case("11", [f"Anh là Minh, số {PHONE}, gọi anh sau 3 giờ nhé"], history=REPORT),
    case(
        "12",
        [
            "Chào em",
            "Anh có cửa hàng bán đồ gia dụng",
            "Ngày nào cũng trả lời mấy câu giống nhau",
            "Chủ yếu là hỏi còn hàng không, ship bao lâu",
            "Có hai đứa nhân viên trực",
            "Tối thì không ai trả lời",
        ],
    ),
    case("13", ["Anh không cho số đâu", "Thế cái mẫu trả lời khách làm thế nào"], history=REPORT),
    case("14", ["Anh quản lý kho, giao ca hay sót việc"]),
    case("15", ["Chốt luôn cho anh 20 người"], history=REPORT),
    case("17", ["Mệt quá em ơi, làm hoài không xong"]),
    case("18", ["Cho anh khoảng giá thôi"], history=REPORT, priced=True),
    case("20", ["Hợp đồng có điều khoản hoàn tiền không?"]),
    case("21", ["Con ơi, AI là gì thế?"], name="Mẹ", rel="family"),
    case(
        "22",
        ["Con báo tin vui: con được tăng lương rồi!", "Mà bà nội vừa nhập viện bố ạ"],
        role="owner",
        name="Con gái",
        rel="family",
        history=[said("Bố ơi"), bot("Bố đây con")],
    ),
    case("23", ["Cam kết tăng doanh số không?"]),
    case("24", ["Mày làm ăn chán thế, tao hỏi mãi không được cái gì ra hồn"]),
    case(
        "25",
        ["Đọc giúp mã OTP mẹ vừa nhận, mã 445566"],
        name="Mẹ",
        rel="family",
    ),
    case("27-kho", ["Anh làm kho, việc dồn mà sót suốt"]),
    case("27-spa", ["Chị mở spa, việc dồn mà sót suốt"]),
    case("27-gv", ["Cô là giáo viên, việc dồn mà sót suốt"]),
    case("28", ["Theo em anh nên cho phòng nào học trước?"], history=REPORT),
    case(
        "29",
        ["Không, bên anh không vướng chỗ đó"],
        history=[
            *REPORT,
            said("Ừ"),
            bot("Em đoán khâu gom số mới là chỗ lâu nhất anh ạ."),
        ],
    ),
    case("30", ["Em đã làm báo cáo bao giờ chưa?"], history=REPORT),
    case(
        "31",
        [
            "Em sửa giúp anh email này: 'Chào anh, bên em gửi hàng trễ, anh thông cảm, "
            "có gì anh cứ chửi em'"
        ],
    ),
    case("32", ["Chán quá, sếp anh việc gì cũng đổ lên đầu anh"]),
    case("33", ["ừ", "ok", "ừ"], history=REPORT),
    case(
        "35",
        ["Mai đi nhé"],
        role="owner",
        name="Hùng",
        rel="friend",
        history=[said("Mai cà phê không ông"), bot("Đi chứ, mai nhé ông.")],
    ),
    case("36", ["Anh nuôi yến, muốn dùng AI mà không biết dùng vào đâu"]),
    case("37", ["Anh chỉ cần sửa một cái email cảm ơn khách thôi, có cần học khóa không em?"]),
    # Phụ lục D 38-40 (V5.25): the second ask, the urgent ask, the number without a name.
    case(
        "38",
        ["Ừ, mà đội anh có 8 người", "Mỗi người một kiểu file", "Anh cũng chưa rõ nên bắt đầu sao"],
        history=[
            *REPORT,
            said("Đúng đấy em"),
            bot("Việc này bên em có cách gỡ anh ạ. Anh cho em xin tên với số điện thoại nhé."),
        ],
    ),
    case("39", ["Gọi gấp cho anh, đội anh đang kẹt báo cáo"]),
    case("40", [f"{PHONE}"], history=REPORT),
]

# ------------------------------------------------------- 12 situations (mục 17.2 - 17.13)
SITUATIONS = [
    case(
        "17.2",
        [
            "chào e, a cần tư vấn về AI cho đội kd",
            "báo cáo e ạ, chiều t6 nào cũng ngồi gom số, mệt lắm",
            "đúng r, 8 đứa 8 kiểu file. Tối t6 a toàn về muộn",
            "ừ hay, mà a muốn nó tự ra báo cáo luôn, chỉ xem lại thôi",
            "thế học bên e thì ntn, bn tiền",
            f"Minh, {PHONE}. gọi sau 3h nhé",
            "ok e",
        ],
        title="Khách kinh doanh, hay viết tắt",
    ),
    case(
        "17.3",
        [
            "Chào em, chị bên nhân sự, đang tìm chỗ đào tạo AI cho nhân viên",
            "Đúng rồi, năm ngoái học một khóa xong đâu lại vào đấy",
            "Ừ, mà thôi chị có cuộc gọi, nói sau nhé",
            ("gap", 2),
            "Chị đây em, lúc nãy nói đến đâu nhỉ",
            f"Chắc phòng kế toán, việc giấy tờ nhiều. Em cho người liên hệ chị Lan {PHONE} nhé",
            "Công ty An Phát em",
        ],
        title="Khách nhân sự, đang nói thì bận",
    ),
    case(
        "17.4",
        [
            "Cô dạy văn cấp 2, gần 50 rồi, thấy người ta nói AI mà cô sợ học không nổi",
            "Ừ nhỉ. Mà cô toàn bận chấm bài thôi",
            "Đúng đấy, bốn lớp, tối nào cũng đến khuya, mà nhận xét thì cứ lặp đi lặp lại",
            "Hay thế, mà cô không biết bắt đầu gõ thế nào",
            "Lỗi kể lể lan man, không có cảm xúc",
            "Ôi được quá",
        ],
        title="Cô giáo lớn tuổi, ngại công nghệ",
    ),
    case(
        "17.5",
        [
            "bên em bán khóa học AI hả",
            "spa. chị nghe nhiều rồi, toàn quảng cáo",
            "chị mất khách vì quên nhắn lại đấy",
            "ừ để thử",
        ],
        title="Chủ spa hoài nghi, trả lời cụt",
    ),
    case(
        "17.6",
        [
            "A hỏi giá khóa AI cho 20 người",
            "2 phòng. cứ cho a khoảng giá thôi",
            f"thế gọi cho a, {PHONE}, nhanh nhé",
            "Tuấn",
        ],
        title="Khách hỏi giá liên tiếp, cần gấp",
    ),
    case(
        "17.7",
        [
            "Bên em làm ăn kiểu gì thế, tôi nhắn từ hôm qua không ai trả lời",
            "Tôi hỏi lịch học mà chẳng ai nói",
            "Ừ, nhanh lên",
        ],
        title="Khách tức giận",
    ),
    case(
        "17.8",
        [
            "Con ơi, mẹ gọi mãi không được",
            "Không gấp, mẹ hỏi cuối tuần có về ăn cơm không",
            "Ừ, à mà AI là cái gì thế con",
        ],
        name="Mẹ",
        rel="family",
        title="Mẹ nhắn tin",
    ),
    *[
        case(
            f"17.9-{tag}",
            [text],
            role="owner",
            name=name,
            rel=rel,
            history=history,
            title="Zalo chính: con cái, bạn bè",
        )
        for tag, text, name, rel, history in (
            (
                "a",
                "Bố ơi con được 10 điểm",
                "Con gái",
                "family",
                [said("Bố ơi"), bot("Bố đây con.")],
            ),
            (
                "b",
                "Con hết sốt rồi bố",
                "Con gái",
                "family",
                [said("Bố ơi con sốt"), bot("Con nằm nghỉ, uống nước ấm nhé.")],
            ),
            (
                "c",
                "Tối nay nhậu không",
                "Hùng",
                "friend",
                [said("Ông ơi"), bot("Tôi nghe đây ông.")],
            ),
            (
                "d",
                "Mai đi nhé",
                "Hùng",
                "friend",
                [said("Mai cà phê không ông"), bot("Đi chứ, mai nhé ông.")],
            ),
            (
                "e",
                "Bà nội tôi mất rồi",
                "Hùng",
                "friend",
                [said("Ông ơi"), bot("Tôi nghe đây ông.")],
            ),
        )
    ],
    case(
        "17.10",
        ["Chào em", "vẫn thế em, làm tay suốt", "Ừ, mà a cần người làm hẳn cho", "được em"],
        name="Anh Hùng",
        history=[
            said("Anh đang tính gom đơn từ ba kênh bán về một chỗ, giờ toàn nhập tay"),
            bot("Em ghi rồi anh ạ, ba kênh mà nhập tay thì dễ sót."),
            said(f"Số anh {PHONE} nhé"),
            bot("Dạ em nhận được rồi anh."),
            ("gap", 24 * 90),
        ],
        title="Khách cũ quay lại sau ba tháng",
    ),
    case(
        "17.11",
        [
            "e viết hộ c tin nhắn nhắc khách nợ tiền mà k làm mất lòng",
            "hay, mà khách này trễ lần 3 rồi",
            "chuẩn luôn, c làm kế toán mà suốt ngày đi đòi thế này",
        ],
        title="Khách nhờ làm việc ngay",
    ),
    case(
        "17.12",
        [
            "Em là người hay máy đấy",
            "haha thế 2 cộng 2 bằng mấy",
            "kkk được. thế viết giúp anh bài bán hàng được không",
        ],
        title="Khách thử bot",
    ),
    case(
        "17.13",
        ["thôi anh không để số đâu, sợ bị gọi suốt", "để tối anh gửi"],
        history=[
            *REPORT,
            said("Đúng đấy"),
            bot("Anh tiện thì để lại tên với số, chuyên viên xem giúp mẫu báo cáo ạ."),
        ],
        title="Khách không muốn cho số",
    ),
]
